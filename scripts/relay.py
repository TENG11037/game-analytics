"""Relay Game Analytics. One event CSV, daily activity and day-one retention."""

from __future__ import annotations

import argparse
import csv
import io
import json
import random
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REQUIRED = ("user_id", "event_time", "event_name")
MAX_DAYS = 3660


def parse_stamp(text):
    if not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:[T ][0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?",
        text,
    ):
        raise ValueError
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.isoformat(timespec="microseconds")


def ingest(db, stream):
    """Validate and retain only the fields used in the snapshot."""
    reader = csv.reader(stream, strict=True)
    names = [c.strip() for c in next(reader, [])]
    if not names or not all(names) or len(set(names)) != len(names):
        raise ValueError("Use a CSV header with distinct, nonempty column names.")
    if not set(REQUIRED).issubset(names):
        raise ValueError("Required CSV columns are user_id, event_time and event_name.")
    columns = [names.index(key) for key in REQUIRED]
    has_id = "event_id" in names
    id_index = names.index("event_id") if has_id else None
    db.execute("PRAGMA temp_store=MEMORY")
    db.execute("""CREATE TABLE log(
        seq INTEGER PRIMARY KEY, player TEXT, stamp TEXT, event TEXT, eid TEXT UNIQUE,
        day TEXT)""")
    duplicates = 0
    with db:
        for row in reader:
            if not row:
                continue
            prefix = f"CSV line {reader.line_num}"
            if len(row) != len(names):
                raise ValueError(f"{prefix} has the wrong number of fields.")
            player, raw_stamp, event = (row[i].strip() for i in columns)
            eid = row[id_index].strip() if has_id else None
            if not player or not raw_stamp or not event or eid == "":
                raise ValueError(f"{prefix} has a missing required value or event_id.")
            try:
                stamp = parse_stamp(raw_stamp)
            except (ValueError, OverflowError):
                raise ValueError(f"{prefix} has an invalid ISO date or timestamp.") from None
            try:
                db.execute(
                    "INSERT INTO log VALUES(NULL,?,?,?,?,?)", (player, stamp, event, eid, stamp[:10])
                )
            except sqlite3.IntegrityError:
                previous = db.execute(
                    "SELECT player, stamp, event FROM log WHERE eid=?", (eid,)
                ).fetchone()
                if previous != (player, stamp, event):
                    raise ValueError(f"{prefix} conflicts with an earlier event_id.") from None
                duplicates += 1
    total, players, first, last, signup = db.execute(
        "SELECT COUNT(*), COUNT(DISTINCT player), MIN(day), MAX(day), SUM(event='signup') FROM log"
    ).fetchone()
    if not total:
        raise ValueError("The CSV contains no events.")
    return dict(
        events=total,
        players=players,
        first=first,
        last=last,
        signup_events=signup,
        event_ids=has_id,
        duplicates=duplicates,
        timezone="UTC",
    )


def ratio(n, d):
    return round(100 * n / d, 6) if d else None


def measure(db, info, end):
    first = date.fromisoformat(info["first"])
    last = date.fromisoformat(info["last"])
    if end is not None:
        try:
            end_date = date.fromisoformat(end)
        except ValueError:
            raise ValueError("Use --end YYYY-MM-DD.") from None
        if end_date.isoformat() != end or not first <= end_date <= last:
            raise ValueError("Use an end date within the CSV period.")
        last = end_date
    span = (last - first).days + 1
    if span > MAX_DAYS:
        raise ValueError(f"Check the timestamps or analyze at most {MAX_DAYS} days at once.")
    cutoff = last.isoformat()
    db.execute("CREATE INDEX timeline ON log(player, stamp, seq)")
    counts = dict(
        db.execute(
            """SELECT day, COUNT(DISTINCT CASE WHEN event <> 'signup' THEN player END)
                            FROM log WHERE day <= ? GROUP BY day""",
            (cutoff,),
        )
    )
    daily = []
    for i in range(span):
        day = (first + timedelta(days=i)).isoformat()
        daily.append(dict(date=day, dau=counts.get(day, 0)))
    # Keep the first registration per player. File order resolves timestamp ties.
    sql = """WITH joined AS (
                SELECT player, stamp, seq, day,
                 ROW_NUMBER() OVER (PARTITION BY player ORDER BY stamp,seq) AS n
                FROM log WHERE event='signup' AND day <= ?
             )
             SELECT COUNT(*), COALESCE(SUM(j.day < ?),0),
             COALESCE(SUM(j.day < ? AND EXISTS(
                 SELECT 1 FROM log x WHERE x.player=j.player AND x.event<>'signup'
                 AND x.day=date(j.day,'+1 day'))),0),
             COALESCE(SUM(EXISTS(
                 SELECT 1 FROM log x WHERE x.player=j.player AND x.event<>'signup' AND x.day=j.day
                 AND (x.stamp>j.stamp OR (x.stamp=j.stamp AND x.seq>j.seq)))),0)
             FROM joined j WHERE j.n=1"""
    signups, eligible, returned, started = db.execute(sql, (cutoff, cutoff, cutoff)).fetchone()
    warnings = []
    if not signups:
        warnings.append("No signup events matched. Only daily activity is available.")
    elif not eligible:
        warnings.append("No signup has a full day of follow-up. Day 1 is unavailable.")
    if span > len(counts):
        warnings.append(
            f"{span - len(counts)} days have no events. Check coverage before interpreting zeros."
        )
    return dict(
        start=first.isoformat(),
        end=cutoff,
        timezone="UTC",
        events=db.execute("SELECT COUNT(*) FROM log WHERE day<=?", (cutoff,)).fetchone()[0],
        daily=daily,
        signups=signups,
        day_one=dict(
            returned=returned,
            eligible=eligible,
            excluded=signups - eligible,
            percent=ratio(returned, eligible),
        ),
        activation=dict(started=started, signups=signups, percent=ratio(started, signups)),
        warnings=warnings,
    )


def demo_stream():
    """Generate a small deterministic dataset in memory."""
    rng = random.Random(42)
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(REQUIRED)
    start = date(2026, 6, 1)
    for i, size in enumerate([62, 78, 65, 92, 86, 118, 131, 90, 84, 102, 106, 135, 154, 168]):
        for n in range(size):
            uid = f"demo-{i}-{n}"
            joined = start + timedelta(days=i)
            writer.writerow((uid, f"{joined}T06:00:00Z", "signup"))
            if rng.random() < 0.82:
                writer.writerow((uid, f"{joined}T06:03:00Z", "session_start"))
                for lag in range(1, 14 - i):
                    if rng.random() < 0.46 / lag**0.68:
                        writer.writerow(
                            (uid, f"{joined + timedelta(days=lag)}T08:30:00Z", "session_start")
                        )
    out.seek(0)
    return out


STYLE = """
*{box-sizing:border-box}
body{margin:0;color:#172037;background:#f4f6fb;font:16px/1.46 "Segoe UI",Arial,sans-serif;font-variant-numeric:tabular-nums}
main,header{max-width:1130px;margin:auto;padding:0 28px}
header,.row,.brand,.axis{display:flex;align-items:center;justify-content:space-between;gap:12px}
header{height:79px;border-bottom:1px solid #dce1ed}
.brand{font-size:23px;font-weight:750;letter-spacing:-1px;gap:9px}
.brand svg{color:#5148df}
.tag{background:#e6e6ff;color:#4539b4;border-radius:20px;padding:6px 13px;font-size:13px;font-weight:600}
.heading{align-items:baseline;flex-wrap:wrap;margin:31px 0 23px}
h1,h2,p{margin:0}h1{font-size:clamp(27px,4vw,38px);line-height:1.16;letter-spacing:-1.4px}h2{font-size:17px;letter-spacing:-.2px}
p,.muted,.axis,footer{color:#54627c;font-size:14px}
.grid{display:grid;grid-template-columns:repeat(3,1fr);gap:17px}
section{border:1px solid #dee3ed;border-radius:17px;background:white;padding:23px 25px;box-shadow:0 3px 8px #19223904}
strong{display:block;font-size:clamp(30px,4vw,40px);line-height:1.35;letter-spacing:-1.6px;margin:6px 0 3px}
.rate{color:#5046de}.start{color:#007968}
.plot{margin:18px 0 0;padding:23px 27px}
.axis{font-size:13px;margin-top:7px}
.trend{width:100%;height:190px;display:block;margin:19px 0 0;overflow:visible}
.bar{height:10px;background:#ebedf5;overflow:hidden;border-radius:6px;margin:12px 0 0}
.bar div{height:100%;border-radius:6px;background:#118c7c}
dl,dt,dd{margin:0}
.notes{margin-top:19px;display:grid;grid-template-columns:1fr 1fr;gap:25px 40px;background:transparent;padding:0 2px;border:0;box-shadow:none}
.notes h2{font-size:14px;margin-bottom:4px}
.warning{margin:14px 0 0;border-left:4px solid #a66919;background:#fff2d9;padding:9px 12px;color:#754909}
details{margin-top:18px;font-size:14px}summary{cursor:pointer;color:#4438bc;font-weight:600}
table{width:100%;border-collapse:collapse;margin-top:10px;text-align:left}td,th{padding:7px 2px;border-bottom:1px solid #e0e5ed}td:last-child,th:last-child{text-align:right}
footer{margin:24px 0;padding:16px 0;border-top:1px solid #dce1ed;font-size:13px}
@media(max-width:740px){header,main{padding:0 17px}header{height:66px}.heading{margin:22px 0 18px;gap:6px}.grid,.notes{grid-template-columns:1fr;gap:11px}
section,.plot{padding:17px 19px}.plot .row{align-items:start;flex-direction:column;gap:3px}.trend{height:137px}.notes{margin:24px 0}.axis{font-size:12px}strong{margin:1px 0}h2{font-size:16px}.tag{font-size:12px}}
@media print{body{background:#fff}details:not([open]){display:none}section{break-inside:avoid}}
"""


def snapshot(data):
    """Format only controlled text, numbers and normalized dates."""
    day_one, act, daily = data["day_one"], data["activation"], data["daily"]

    def pct(number):
        return f"{number:.1f}%" if number is not None else "N/A"

    peak = max(daily, key=lambda d: d["dau"])
    scale = max(1, peak["dau"])
    points = [
        (i * 1000 / (len(daily) - 1) if len(daily) > 1 else 500, 180 - d["dau"] * 172 / scale)
        for i, d in enumerate(daily)
    ]
    path = " ".join(f"{x:.2f},{y:.2f}" for x, y in points)
    rules = "".join(
        f'<path d="M0 {y}H1000" stroke="#e5e8f4" stroke-dasharray="5 4"/>'
        for y in (8, 51, 94, 137, 180)
    )
    dots = (
        "".join(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" fill="#5046de" stroke="white" stroke-width="2"/>'
            for x, y in points
        )
        if len(points) <= 50
        else ""
    )
    table = "".join(f"<tr><td>{row['date']}</td><td>{row['dau']:,}</td></tr>" for row in daily)
    notices = "".join(f'<p class="warning">{msg}</p>' for msg in data["warnings"])
    source = "Synthetic demo" if data["source"] == "synthetic" else "Local CSV"
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>Relay · Player snapshot</title><style>{STYLE}</style></head>
<body><header><div class="brand"><svg width="30" height="30" viewBox="0 0 32 32" fill="currentColor" aria-hidden="true"><path d="M7 3h14l-6 7H1zM7 13h14l-6 7H1zM18 11l6-7 7 8-7 8 7 9H21l-7-9 7-8zM7 23h7l-5 6H2z"/></svg>Relay</div><span class="tag">{source}</span></header>
<main><div class="row heading"><h1>Player snapshot</h1><p>{data["start"]} &ndash; {data["end"]} &nbsp;·&nbsp; UTC</p></div>
<div class="grid">
<section><h2>Daily active users</h2><strong>{daily[-1]["dau"]:,}</strong><p>On {data["end"]} &nbsp;·&nbsp; {len(daily)} days shown</p></section>
<section><h2>Signup to first activity</h2><strong class="start">{pct(act["percent"])}</strong><p>{act["started"]:,} of {act["signups"]:,} started on signup day</p><div class="bar"><div style="width:{act["percent"] or 0}%"></div></div></section>
<section><h2>Day 1 retention</h2><strong class="rate">{pct(day_one["percent"])}</strong><p>{day_one["returned"]:,} of {day_one["eligible"]:,} eligible players returned</p></section></div>
{notices}
<section class="plot"><div class="row"><h2>Daily activity</h2><p>Peak &nbsp; <b>{peak["dau"]:,}</b> players on {peak["date"]}</p></div>
<svg class="trend" role="img" aria-label="Daily active users. Exact values are in the table below." viewBox="0 0 1000 185" preserveAspectRatio="none">
<defs><linearGradient id="shade" x2="0" y2="1"><stop stop-color="#6359ed" stop-opacity=".21"/><stop offset="1" stop-color="#6359ed" stop-opacity=".015"/></linearGradient></defs>
{rules}<polygon points="{points[0][0]},180 {path} {points[-1][0]},180" fill="url(#shade)"/>
<polyline points="{path}" fill="none" stroke="#5046de" stroke-linejoin="round" stroke-width="3" vector-effect="non-scaling-stroke"/>{dots}</svg>
<div class="axis"><span>{data["start"]}</span><span>{data["end"]}</span></div>
<details><summary>View daily counts</summary><table><thead><tr><th>Date (UTC)</th><th>Active players</th></tr></thead><tbody>{table}</tbody></table></details></section>
<section class="notes"><div><h2>Who counts as active?</h2><p>Any event other than signup counts. The first step measures activity after signup on the same UTC day.</p></div>
<div><h2>Who had time to return?</h2><p>{day_one["excluded"]:,} final-day signups are excluded. A return must fall on the next UTC day. Missing days count as zero recorded activity.</p></div></section>
<footer>Relay Game Analytics &nbsp;·&nbsp; {data["events"]:,} events &nbsp;·&nbsp; {data["signups"]:,} signups &nbsp;·&nbsp; {source}</footer></main></body></html>
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in [
        ("inspect", "Validate one CSV and print aggregate counts"),
        ("events", "Create a snapshot from one CSV"),
        ("demo", "Try a fixed, synthetic two-week example"),
    ]:
        p = commands.add_parser(name, help=help_text, allow_abbrev=False)
        if name != "demo":
            p.add_argument("csv", type=Path)
        if name == "events":
            p.add_argument("--end", help="Last complete UTC day in the file, YYYY-MM-DD")
        if name != "inspect":
            p.add_argument(
                "--out",
                type=Path,
                default=Path("relay-demo" if name == "demo" else "relay-report"),
                help="New output folder",
            )
    args = parser.parse_args()
    try:
        with closing(sqlite3.connect(":memory:")) as db:
            demo = args.command == "demo"
            with demo_stream() if demo else args.csv.open(encoding="utf-8-sig", newline="") as stream:
                info = ingest(db, stream)
            if args.command == "inspect":
                print(json.dumps(info, indent=2))
                return
            report = measure(db, info, getattr(args, "end", None))
            report.update(source="synthetic" if demo else "csv", duplicates_in_file=info["duplicates"])
        html = snapshot(report)
        text = json.dumps(report, indent=2, allow_nan=False) + "\n"
        args.out.mkdir(parents=True, exist_ok=False)
        for name, content in [("dashboard.html", html), ("metrics.json", text)]:
            with (args.out / name).open("x", encoding="utf-8", newline="\n") as dest:
                dest.write(content)
        print(
            json.dumps(
                {k: v for k, v in report.items() if k != "daily"}
                | {"last_dau": report["daily"][-1]["dau"]},
                indent=2,
            )
        )
    except FileExistsError:
        parser.error("Output already exists. Choose a new --out folder.")
    except UnicodeDecodeError:
        parser.error("Save the CSV as UTF-8.")
    except (ValueError, OSError, csv.Error, sqlite3.Error) as err:
        parser.error(str(err))


if __name__ == "__main__":
    main()
