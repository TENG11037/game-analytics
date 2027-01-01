"""Offline CLI, deterministic Relay scenario, and export boundary."""

from __future__ import annotations

import csv
import json
import random
import sqlite3
import tempfile
from contextlib import closing
from datetime import date
from pathlib import Path

from .analysis import summarize
from .ingest import ingest

ROOT = Path(__file__).resolve().parent.parent
DEMO_FUNNEL = ["signup", "session_start", "tutorial_start", "tutorial_complete", "raid_enter"]
DEMO_HEADER = [
    "user_id",
    "event_time",
    "event_name",
    "event_id",
    "platform",
    "amount",
    "currency",
    "variant",
]


def add_commands(sub):
    demo = sub.add_parser("demo", help="Generate synthetic events and a full interactive report")
    demo.add_argument("--seed", type=int, default=42)
    demo.add_argument("--days", type=int, default=84)
    demo.add_argument("--users-per-day", type=int, default=70)
    demo.set_defaults(
        tz="+00:00",
        encoding="utf-8-sig",
        delimiter="comma",
        map=[],
        purchase="purchase",
        currency="USD",
        signup="signup",
        through=None,
        cohort="signup",
    )
    check = sub.add_parser(
        "inspect", help="Validate an event CSV, show the mapping and counts without user IDs"
    )
    events = sub.add_parser("events", help="Analyze an event CSV locally")
    for p in (check, events):
        p.add_argument("csv", type=Path)
        p.add_argument(
            "--tz", default="+00:00", help="Fixed report offset. For negatives use --tz=-05:00"
        )
        p.add_argument(
            "--encoding", choices=("utf-8-sig", "gb18030", "utf-16"), default="utf-8-sig"
        )
        p.add_argument("--delimiter", choices=("comma", "tab", "semicolon"), default="comma")
        p.add_argument(
            "--map",
            action="append",
            default=[],
            metavar="FIELD=COLUMN",
            help="Repeat for custom headers",
        )
        p.add_argument("--purchase", default="purchase", help="Exact payment event name")
        p.add_argument("--currency", help="Three-letter currency code for single-currency data")
    events.add_argument(
        "--signup", default="signup", help="Registration event, excluded from active play"
    )
    events.add_argument("--cohort", choices=("auto", "signup", "first_seen"), default="auto")
    events.add_argument(
        "--through", help="Last confirmed complete day, including any trailing inactive days"
    )
    for p in (events, demo):
        p.add_argument(
            "--out",
            type=Path,
            default=Path("relay-demo" if p is demo else "relay-report"),
            help="New report directory. Existing directories are never replaced",
        )
        p.add_argument("--start", help="First report date, YYYY-MM-DD")
        p.add_argument("--end", help="Last report date inclusive, YYYY-MM-DD")
        p.add_argument(
            "--funnel",
            nargs="+",
            metavar="EVENT",
            help="2–20 sequential events, ordered by time then input row",
        )
        p.add_argument("--ab-days", type=int, default=7, help="Complete days after first exposure")
        p.add_argument(
            "--control", help="Name of reference variant, default first in lexical order"
        )


def synthetic_csv(file, generate, args):
    """Use the original SQLite simulation. Add reproducible illustrative assignment and payments."""
    rng = random.Random(args.seed + 193)
    with (
        closing(sqlite3.connect(":memory:")) as db,
        file.open("w", encoding="utf-8", newline="") as stream,
    ):
        generate(
            db,
            seed=args.seed,
            start=date(2025, 9, 1),
            days=args.days,
            users_per_day=args.users_per_day,
        )
        writer = csv.writer(stream)
        writer.writerow(DEMO_HEADER)
        eid = 0

        def emit(day, minute, name, amount=""):
            nonlocal eid
            eid += 1
            stamp = f"{day}T{minute // 60:02}:{minute % 60:02}:00Z"
            writer.writerow(
                [uid, stamp, name, eid, device, amount, "USD" if amount else "", variant]
            )

        for uid, signup, device in db.execute(
            "SELECT player_id,signup_date,platform FROM players ORDER BY player_id"
        ):
            variant = rng.choice(("A", "B"))
            emit(signup, rng.randrange(60), "signup")
            last = None
            minute = 0
            for session, when in db.execute(
                "SELECT session_id,session_date FROM sessions WHERE player_id=? ORDER BY session_date,session_id",
                (uid,),
            ):
                minute = rng.randint(90, 680) if last != when else minute + 100
                last = when
                emit(when, minute, "session_start")
                for lag, kind in db.execute(
                    "SELECT event_minute,event_type FROM events WHERE session_id=? ORDER BY event_minute,event_id",
                    (session,),
                ):
                    emit(when, minute + lag, kind)
                if rng.random() < (0.032 if variant == "A" else 0.046):
                    emit(
                        when,
                        minute + 4,
                        "purchase",
                        rng.choices(("1.99", "4.99", "9.99", "19.99"), (5, 4, 2, 1))[0],
                    )


def csv_cell(val):
    # Prevent spreadsheet formula evaluation. JSON preserves the original aggregate label.
    if isinstance(val, str) and val.lstrip().startswith(
        ("=", "+", "-", "@", "＝", "＋", "－", "＠")
    ):
        return "'" + val
    return val


def export(result, out):
    (out / "metrics.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8"
    )
    tables = {
        key: result[key]
        for key in ("daily", "retention", "cohorts", "platforms", "funnel", "segments")
    }
    tables["experiment"] = result["experiment"]["groups"]
    tables["value"] = result["value"]["observed"]
    tables["summary"] = [result["summary"]]
    for name, rows in tables.items():
        if not rows:
            continue
        with (out / f"{name}.csv").open("w", newline="", encoding="utf-8-sig") as stream:
            writer = csv.writer(stream)
            writer.writerow(rows[0].keys())
            writer.writerows([csv_cell(v) for v in row.values()] for row in rows)
    template = (ROOT / "assets" / "dashboard.html").read_text(encoding="utf-8")
    payload = (
        json.dumps(result, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
        .replace("&", r"\u0026")
    )
    html = template.replace("__METRICS__", payload)
    (out / "dashboard.html").write_text(html, encoding="utf-8")


def read_events(db, path, args):
    try:
        with path.open(encoding=args.encoding, newline="") as source:
            return ingest(db, source, args)
    except UnicodeDecodeError:
        raise ValueError("Cannot decode CSV. Try --encoding gb18030 or --encoding utf-16") from None


def run(args, generate):
    if args.operation == "inspect":
        with closing(sqlite3.connect("")) as db:
            info = read_events(db, args.csv, args)
            print(json.dumps(info, indent=2, ensure_ascii=False))
        return
    out = args.out.absolute()
    if out.exists() or out.is_symlink():
        raise ValueError(f"Choose a NEW --out directory. Already exists: {out}")
    if args.operation == "events" and not args.csv.is_file():
        raise ValueError(f"CSV not found: {args.csv}")
    out.parent.mkdir(parents=True, exist_ok=True)
    # Stage a complete report on the destination volume. Never merge with a prior report.
    with tempfile.TemporaryDirectory(dir=out.parent, prefix=".relay-") as temp:
        work = Path(temp) / "report"
        work.mkdir()
        if args.operation == "demo":
            args.csv = work / "synthetic_events.csv"
            synthetic_csv(args.csv, generate, args)
            args.funnel = args.funnel or DEMO_FUNNEL
        with closing(sqlite3.connect("")) as db:
            info = read_events(db, args.csv, args)
            result = summarize(db, info, args)
        export(result, work)
        if out.exists():
            raise ValueError(f"Destination already exists: {out}")
        work.rename(out)
    print(
        json.dumps(
            {
                "dashboard": str(out / "dashboard.html"),
                "source": result["source"],
                "summary": result["summary"],
                "retention": result["retention"],
                "warnings": result["warnings"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
