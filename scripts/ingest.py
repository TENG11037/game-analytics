"""Strict event-log import. Use an ephemeral SQLite DB and keep identifiers out of outputs."""

from __future__ import annotations

import csv
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

ALIASES = {
    "user_id": ("player_id", "uid", "user"),
    "event_time": ("timestamp", "event_timestamp", "datetime", "time", "event_date", "date"),
    "event_name": ("event", "event_type", "action"),
    "event_id": (),
    "platform": ("os",),
    "signup_date": ("registration_date", "install_date"),
    "amount": ("revenue", "price"),
    "currency": (),
    "variant": ("experiment_group", "ab_group"),
}
REQUIRED = ("user_id", "event_time", "event_name")
DAY_US = 86400 * 1_000_000
EPOCH = date(1970, 1, 1)


def day(value):
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", value):
        raise ValueError("expected YYYY-MM-DD")
    return date.fromisoformat(value)


def offset(value):
    if not re.fullmatch(r"[+-]\d\d:[0-5]\d", value):
        raise ValueError("Use a fixed offset such as +08:00 or +00:00")
    minutes = int(value[1:3]) * 60 + int(value[-2:])
    if minutes > 840:
        raise ValueError("UTC offset must be within ±14 hours")
    return timezone(timedelta(minutes=minutes if value[0] == "+" else -minutes))


def local_us(value, tz):
    """Microseconds since a local 1970 midnight, for exact ordering and calendar bins."""
    epoch = datetime(1970, 1, 1)
    if value.isascii() and value.isdigit() and len(value) in (10, 13, 16):
        return int(value) * 10 ** (16 - len(value)) + int(
            tz.utcoffset(None).total_seconds() * 1_000_000
        )
    if not re.fullmatch(
        r"\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:\.\d{1,6})?)?(?:Z|[+-]\d\d:\d\d)?)?", value
    ):
        raise ValueError("event_time must be an ISO date, timestamp, or 10/13/16-digit Unix time")
    try:
        parsed = datetime.fromisoformat(
            value.removesuffix("Z") + ("+00:00" if value.endswith("Z") else "")
        )
    except ValueError:
        raise ValueError("invalid event_time, check calendar date and clock") from None
    if parsed.tzinfo:
        parsed = parsed.astimezone(tz).replace(tzinfo=None)
    d = parsed - epoch
    return d.days * DAY_US + d.seconds * 1_000_000 + d.microseconds


def mapping(names, overrides):
    columns = {}
    for i, name in enumerate(names):
        key = name.strip().casefold()
        if key in columns or not key:
            raise ValueError("CSV has a duplicate or empty column name")
        columns[key] = i
    selected = {}
    for pair in overrides:
        field, sep, source = pair.partition("=")
        if not sep or field not in ALIASES or source.strip().casefold() not in columns:
            raise ValueError(
                "Invalid --map, use e.g. --map user_id=PlayerKey with an existing column"
            )
        if field in selected:
            raise ValueError(f"Duplicate mapping for {field}")
        selected[field] = columns[source.strip().casefold()]
    for field, aliases in ALIASES.items():
        if field in selected:
            continue
        hits = [
            columns[s]
            for s in (field, *aliases)
            if s in columns and columns[s] not in selected.values()
        ]
        if len(hits) > 1 and field not in columns:
            raise ValueError(f"Ambiguous {field}. Select one column with --map {field}=COLUMN")
        if hits:
            selected[field] = hits[0]
    if len(set(selected.values())) < len(selected):
        raise ValueError("A single column cannot represent two fields")
    missing = set(REQUIRED) - selected.keys()
    if missing:
        raise ValueError(
            "Missing CSV fields " + ", ".join(sorted(missing)) + ". Use --map FIELD=COLUMN"
        )
    return selected


def cents(value):
    if not value:
        return None
    try:
        price = Decimal(value)
        if not price.is_finite() or not 0 <= price <= 10**12 or price.as_tuple().exponent < -18:
            raise ValueError
        small = price * 100
        if small != small.to_integral_value():
            raise ValueError
        return int(small)
    except (InvalidOperation, ValueError):
        raise ValueError(
            "purchase amount must be nonnegative with at most two decimal places"
        ) from None


def clean_label(value):
    if len(value) > 128 or not value.isprintable() and value:
        raise ValueError("event, variant and platform labels must be printable and ≤128 characters")
    return value


def ingest(db: sqlite3.Connection, stream, args):
    tz = offset(args.tz)
    reader = csv.reader(
        stream, delimiter={"comma": ",", "tab": "\t", "semicolon": ";"}[args.delimiter], strict=True
    )
    names = next(reader, None)
    if not names:
        raise ValueError("Expected a header and at least one event")
    cols = mapping(names, args.map)
    db.execute("""CREATE TABLE log(
        seq INTEGER PRIMARY KEY, uid TEXT NOT NULL, stamp INTEGER NOT NULL, name TEXT NOT NULL,
        platform TEXT, signup TEXT, amount INTEGER, variant TEXT, currency TEXT, eid TEXT UNIQUE)""")
    duplicate = missing_amount = purchases = n = 0
    currency = args.currency.upper() if args.currency else None
    if currency and not re.fullmatch("[A-Z]{3}", currency):
        raise ValueError("Use a three-letter currency code")
    with db:
        for row in reader:
            if not row:
                continue
            n += 1
            try:
                if len(row) != len(names):
                    raise ValueError(f"expected {len(names)} fields, got {len(row)}")
                fields = {k: row[i].strip() for k, i in cols.items()}
                if any(not fields[k] for k in REQUIRED):
                    raise ValueError("empty user_id, event_time or event_name")
                uid = fields["user_id"]
                stamp = local_us(fields["event_time"], tz)
                event = clean_label(fields["event_name"])
                platform = clean_label(fields.get("platform", ""))
                variant = clean_label(fields.get("variant", ""))
                signup = fields.get("signup_date", "")
                if signup and (day(signup) - EPOCH).days > stamp // DAY_US:
                    raise ValueError("signup_date is later than event day")
                money = code = None
                if event == args.purchase:
                    money = cents(fields.get("amount", ""))
                    code = fields.get("currency", "").upper() or None
                    if code and not re.fullmatch("[A-Z]{3}", code):
                        raise ValueError("invalid purchase currency")
                    if code and currency and code != currency:
                        raise ValueError(
                            "multiple or conflicting purchase currencies, split the data before analysis"
                        )
                    currency = currency or code
                eid = fields.get("event_id") or None
                if "event_id" in cols and not eid:
                    raise ValueError("event_id must be populated on every row when supplied")
                values = (uid, stamp, event, platform, signup, money, variant, code, eid)
                try:
                    db.execute("INSERT INTO log VALUES(NULL,?,?,?,?,?,?,?,?,?)", values)
                except sqlite3.IntegrityError:
                    old = db.execute("SELECT * FROM log WHERE eid=?", (eid,)).fetchone()
                    if not old or tuple(old)[1:] != values:
                        raise ValueError("conflicting rows for one event_id") from None
                    duplicate += 1
                    continue
                if event == args.purchase:
                    purchases += 1
                    missing_amount += money is None
            except (ValueError, OverflowError) as error:
                raise ValueError(f"CSV line {reader.line_num}: {error}") from None
    if n == duplicate:
        raise ValueError("CSV has no event rows")
    db.execute("CREATE INDEX stream_order ON log(uid,stamp,seq)")
    lo, hi, players = db.execute(
        "SELECT MIN(stamp),MAX(stamp),COUNT(DISTINCT uid) FROM log"
    ).fetchone()
    top = db.execute(
        "SELECT name, COUNT(*) n FROM log GROUP BY name ORDER BY n DESC, name LIMIT 30"
    )
    return {
        "columns": {k: names[i].strip() for k, i in cols.items()},
        "purchase_event": args.purchase,
        "matched_purchases": purchases,
        "events": n - duplicate,
        "duplicates": duplicate,
        "players": players,
        "missing_amount": missing_amount,
        "currency": currency,
        "utc_offset": args.tz,
        "has_event_ids": "event_id" in cols,
        "first": str(EPOCH + timedelta(days=lo // DAY_US)),
        "last": str(EPOCH + timedelta(days=hi // DAY_US)),
        "top_events": dict(top),
    }
