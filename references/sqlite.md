# The original Relay simulator

The original scenario models an extraction game with three roles. Python generates a fixed observation window in SQLite. Six SQL queries produce an offline dashboard and aggregate files. This workflow is useful for studying sessions, tutorial ordering, and raid outcomes.

## Reproduce the 42-day scenario

Run the following from the repository root.

```bash
python analytics.py all --out build --seed 42
python -m unittest test_metrics -v
```

Open `build/report/dashboard.html` or the [saved example](../dashboard.html). The simulator refuses to overwrite an existing database by default. Select a fresh output directory. The legacy `--replace` option deletes and recreates the selected database.

To generate a separate scenario and query a subset of the observation period, run

```bash
python analytics.py generate --db build/scenario.db --seed 123 --days 56 --users-per-day 85
python analytics.py report --db build/scenario.db --start 2025-09-08 --end 2025-09-28 --out build/subset
```

The report command opens the database read-only. Both dates are inclusive and must fall inside the simulation period.

## Data model

The [schema](../schema.sql) defines primary keys, foreign keys, constraints, and indexes.

| Table | One row represents | Relevant fields |
| --- | --- | --- |
| `players` | A signup | `player_id`, `signup_date`, `platform`, `region` |
| `sessions` | A game session | `session_id`, `player_id`, `session_date`, `minutes` |
| `events` | A milestone in a session | `event_id`, `session_id`, `event_minute`, `event_type` |
| `raids` | A completed raid | `raid_id`, `session_id`, `role`, `extracted` |
| `dataset_meta` | A configuration entry | `key`, `value` |

## How the SQL works

| Query | Question | Design choice |
| --- | --- | --- |
| [Daily activity](../daily.sql) | How many users played and how often? | A recursive calendar preserves inactive days. Distinct players and sessions are separate measures. |
| [Retention](../retention.sql) | Did a player return on day 1 or day 7? | An existence check counts each return once. Eligibility depends on the target day. |
| [Cohorts](../cohorts.sql) | How does retention vary by signup week? | Weeks start on Monday. Sum eligible and returning players before calculating an overall rate. |
| [Funnel](../funnel.sql) | Who completed the tutorial and entered a raid? | The ordered milestones must occur in one session on signup day. Events use minute offsets. |
| [Role outcomes](../balance.sql) | What share of finished raids led to extraction? | The denominator is completed raids. A player can contribute several raids. |
| [Platform retention](../platform_retention.sql) | How does day 7 retention vary by platform? | Group by signup platform and report the eligible population. |

## Expected results

For seed 42 with 42 days and a base of 70 signups per day, the [saved metrics](../metrics.json) contain 3,296 simulated signups. Day 1 retention is 1,531 of 3,216 (47.61%). Day 7 retention is 264 of 2,742 (9.63%). Of 2,043 players who completed the tutorial, 1,779 entered a raid.

The generator assigns activity and role probabilities. They illustrate the effects of assumptions on aggregate data. The results cannot establish real game balance or commercial performance. See the [event workflow](../README.md) for arbitrary event names, cross-session paths, and payment data.
