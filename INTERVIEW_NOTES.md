# Project walkthrough

Relay began as a seeded game simulator and a set of SQLite queries. The same project now accepts game event logs and runs as a local agent skill. The shipped examples use synthetic events. The game, players, purchases, and experiment assignments are fictional.

## Walk through a small event log

```bash
python -X utf8 analytics.py events assets/example.csv --out relay-report --funnel signup session_start purchase
```

Open `relay-report/dashboard.html` beside [the 13 source rows](assets/example.csv). These checks are small enough to reproduce by hand.

### Why can sessions exceed DAU?

On January 2, player `p01` starts sessions at 11:00 and 15:30 UTC. The two events contribute one daily active player. Rolling seven-day and thirty-day counts also deduplicate players across days.

### Why is D30 retention 50% with three signups?

Players `p01` and `p02` registered on January 1. Only `p01` returned on January 31. Player `p03` registered on January 7, so the log ends before their day 30. The eligible count is two and the returning count is one.

Repeat the command with `--end 2026-01-08` and a fresh output directory. Now neither January 1 player has enough follow-up for D30. The report shows an unavailable rate.

### Why might a payer fall out of a purchase funnel?

The example has three signups, three players who started sessions, and one payer. Imagine moving the payment by `p02` to just before their first session. The same USD 4.99 would count toward revenue, but the purchase would no longer complete the specified sequence.

## Discuss the statistical choices

- Start with the denominator and the observation window. Explain why the [original SQL funnel](funnel.sql) and a custom event funnel can produce different results.
- In [the experiment logic](scripts/models.py), each eligible player contributes one binary outcome. Explain exclusions for insufficient follow-up or switching groups. Check assignment quality before attributing a difference to treatment.
- The inactivity model predicts a seven-day absence. Compare its Brier score against the historical baseline on a later period. One validation week provides limited evidence about future performance.
- Show [the event tests](test_events.py) and [the SQL tests](test_metrics.py) with `python -m unittest discover -v`. Discuss how missing dates, duplicate transactions, and out-of-order events change the interpretation.

This project used AI assistance. Describe the parts you can reproduce and explain independently. Treat all demonstration results as simulation outputs.
