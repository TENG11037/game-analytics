"""Turn one ordered SQLite cursor into user-level metrics and aggregate exports."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import timedelta
from itertools import groupby
from operator import itemgetter

from .ingest import DAY_US, EPOCH, day
from .models import Inactivity, ValueCurve, experiment, fraction, pct, segments

LAGS = (1, 7, 30)


def roll(changes, active, width, days):
    """Accumulate disjoint intervals when this player is counted in a trailing window."""
    prev_end = 0
    for d in sorted(active):
        start = max(prev_end, d)
        end = min(days, d + width)
        if end > start:
            changes[start] += 1
            changes[end] -= 1
            prev_end = end


def retention(counts):
    result = []
    for lag in LAGS:
        n, r = counts[lag, "eligible"], counts[lag, "retained"]
        result.append(
            {"lag": lag, "eligible_players": n, "returning_players": r, "retention_pct": pct(r, n)}
        )
    return result


def summarize(db, info, args):
    first, last = day(info["first"]), day(info["last"])
    through = day(args.through) if args.through else last
    lo, hi = (day(args.start) if args.start else first), (day(args.end) if args.end else through)
    if not first <= lo <= hi <= through or through < last:
        raise ValueError("Expected first event ≤ start ≤ end ≤ through and through ≥ last event")
    days = (hi - lo).days + 1
    if days > 3660:
        raise ValueError("Choose a report interval of 3660 days or less")
    zero = (lo - EPOCH).days
    stop = (zero + days) * DAY_US
    if args.signup == args.purchase:
        raise ValueError("Signup and purchase must refer to different events")
    if not 1 <= args.ab_days <= 90:
        raise ValueError("--ab-days must be between 1 and 90")
    if args.funnel and (len(args.funnel) < 2 or len(args.funnel) > 20):
        raise ValueError("Use 2–20 ordered event names after --funnel")
    actual = db.execute(
        """SELECT EXISTS(SELECT 1 FROM log WHERE stamp<? AND
                          (name=? OR signup<>''))""",
        (stop, args.signup),
    ).fetchone()[0]
    mode = ("signup" if actual else "first_seen") if args.cohort == "auto" else args.cohort
    if mode == "signup" and not actual:
        raise ValueError(
            "No signup_date or matching signup event. Check --signup or choose --cohort first_seen"
        )
    paid, missing, uncoded = db.execute(
        """SELECT count(*),count(*)-count(amount),count(*)-count(currency)
        FROM log WHERE name=? AND stamp>=? AND stamp<?""",
        (args.purchase, zero * DAY_US, stop),
    ).fetchone()
    if not args.currency and 0 < uncoded < paid:
        raise ValueError(
            "Some purchases lack a currency. Specify --currency only for confirmed single-currency data"
        )
    priced = paid > 0 and missing == 0
    funnel = args.funnel or ["cohort", "active", "payer"]
    progress = [0] * len(funnel)
    overall = Counter()
    weekly = defaultdict(Counter)
    platform = defaultdict(Counter)
    daily = [Counter() for i in range(days)]
    rolling = {w: Counter() for w in (7, 30)}
    arms = defaultdict(lambda: [0, 0])
    excluded = Counter()
    risk = Inactivity(days)
    curve = ValueCurve()
    features = []
    window_events = Counter()
    source = db.execute(
        """SELECT uid,stamp,name,platform,signup,amount,variant,seq FROM log
                         WHERE stamp<? ORDER BY uid,stamp,seq""",
        (stop,),
    )
    for _, iterator in groupby(source, itemgetter(0)):
        rows = list(iterator)
        if rows[-1][1] < (zero - 29) * DAY_US:
            continue
        observed = rows[0][1] // DAY_US - zero
        explicit = {r[4] for r in rows if r[4]}
        if len(explicit) > 1:
            raise ValueError(f"Conflicting signup dates for the player at event #{rows[0][7]}")
        declared = next((r[1] // DAY_US - zero for r in rows if r[2] == args.signup), None)
        if explicit:
            signed = (day(next(iter(explicit))) - lo).days
            if declared is not None and signed != declared:
                raise ValueError(f"Signup event conflicts with signup_date at event #{rows[0][7]}")
        else:
            signed = declared
        cohort = observed if mode == "first_seen" else signed
        active = set()
        payment_days = set()
        spent = 0
        payments = []
        steps = 0
        exposure = None
        converted = False
        variants = set()
        device = next((row[3] for row in rows if row[3]), "—")
        for _, stamp, name, _, _, money, variant, _ in rows:
            d = stamp // DAY_US - zero
            if variant:
                variants.add(variant)
                if exposure is None:
                    exposure = (stamp, variant)
            if name != args.signup:
                active.add(d)
            if d < 0:
                continue
            daily[d]["events"] += 1
            window_events[name] += 1
            if name == args.purchase:
                payment_days.add(d)
                daily[d]["cents"] += money or 0
                spent += money or 0
                payments.append((d, money or 0))
                if exposure and stamp < exposure[0] + args.ab_days * DAY_US:
                    converted = True
            if args.funnel and steps < len(funnel) and name == funnel[steps]:
                progress[steps] += 1
                steps += 1
        for width, changes in rolling.items():
            roll(changes, active, width, days)
        active = {d for d in active if d >= 0}
        for d in active:
            daily[d]["dau"] += 1
        for d in payment_days:
            daily[d]["payers"] += 1
        if active:
            overall["active"] += 1
            overall["payers"] += bool(payment_days)
            overall["cents"] += spent
            features.append((days - 1 - max(active), len(active), spent if priced else 0))
            risk.add(active)
        if exposure and exposure[0] >= zero * DAY_US:
            if len(variants) != 1:
                excluded["crossover"] += 1
            else:
                arm = arms[exposure[1]]
                if exposure[0] + args.ab_days * DAY_US > stop:
                    excluded["immature"] += 1
                else:
                    arm[0] += 1
                    arm[1] += converted
        if cohort is None:
            overall["unknown"] += bool(active)
            continue
        if not 0 <= cohort < days:
            continue
        daily[cohort]["new_players"] += 1
        signup_day = lo + timedelta(days=cohort)
        week = str(signup_day - timedelta(days=signup_day.weekday()))
        for counter in (overall, weekly[week], platform[device]):
            counter["size"] += 1
            for lag in LAGS:
                if cohort + lag < days:
                    counter[lag, "eligible"] += 1
                    counter[lag, "retained"] += cohort + lag in active
        if not args.funnel:
            progress[0] += 1
            progress[1] += any(d >= cohort for d in active)
            progress[2] += any(d >= cohort for d in payment_days)
        curve.add(days - 1 - cohort, [(d - cohort, v) for d, v in payments])

    series = []
    running = Counter()
    for i, row in enumerate(daily):
        for w in rolling:
            running[w] += rolling[w][i]
        series.append(
            {
                "day": str(lo + timedelta(days=i)),
                "dau": row["dau"],
                "wau": running[7],
                "mau": running[30],
                "new_players": row["new_players"],
                "events": row["events"],
                "payers": row["payers"],
                "revenue": row["cents"] / 100 if priced else None,
            }
        )
    steps = []
    for i, (stage, count) in enumerate(zip(funnel, progress)):
        prev = progress[max(0, i - 1)]
        steps.append(
            {
                "stage": stage,
                "players": count,
                "overall_pct": pct(count, progress[0]),
                "step_pct": pct(count, prev),
                "lost": prev - count,
            }
        )

    def grouped(groups, label):
        return [
            {label: name, "players": c["size"], **v}
            for name, c in sorted(groups.items())
            for v in retention(c)
        ]

    summary = {
        "days": days,
        "events": sum(window_events.values()),
        "active": overall["active"],
        "new_players": overall["size"],
        "mean_dau": round(sum(r["dau"] for r in series) / days, 2),
        "dau": series[-1]["dau"],
        "wau": series[-1]["wau"],
        "mau": series[-1]["mau"],
        "payers": overall["payers"],
        "purchases": paid,
        "conversion_pct": pct(overall["payers"], overall["active"]),
        "revenue": overall["cents"] / 100 if priced else None,
        "arpu": fraction(overall["cents"], 100 * overall["active"]) if priced else None,
        "arppu": fraction(overall["cents"], 100 * overall["payers"]) if priced else None,
    }
    warnings = []
    if not window_events:
        warnings.append("empty_window")
    if mode == "first_seen":
        warnings.append("first_seen")
    if overall["unknown"]:
        warnings.append("unknown_signup")
    if not info["has_event_ids"]:
        warnings.append("no_ids")
    if info["duplicates"]:
        warnings.append("duplicates")
    if not paid:
        warnings.append("no_purchases")
    elif missing:
        warnings.append("missing_amount")
    elif not info["currency"]:
        warnings.append("currency_unknown")
    if (lo - first).days < 29:
        warnings.append("short_history")
    if args.funnel and any(event not in window_events for event in args.funnel):
        warnings.append("missing_steps")
    if hi > last:
        warnings.append("trailing_zeros")
    return {
        "version": 1,
        "source": "synthetic" if args.operation == "demo" else "csv",
        "seed": args.seed if args.operation == "demo" else None,
        "start": str(lo),
        "end": str(hi),
        "cohort": mode,
        "signup_event": args.signup,
        "purchase_event": args.purchase,
        "input": info,
        "warnings": warnings,
        "unknown_signup": overall["unknown"],
        "missing_amount": missing,
        "summary": summary,
        "daily": series,
        "retention": retention(overall),
        "cohorts": grouped(weekly, "week"),
        "platforms": grouped(platform, "platform"),
        "funnel": steps,
        "funnel_mode": "ordered" if args.funnel else "cohort",
        "experiment": experiment(arms, args.control, dict(excluded), args.ab_days),
        "segments": segments(features, priced),
        "risk": risk.result(),
        "value": curve.result(priced),
    }
