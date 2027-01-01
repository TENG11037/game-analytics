# Event data and metric definitions

One CSV row represents one event. Use pseudonymous user IDs, with no personal information in labels or header names. The CLI runs locally. Temporary SQLite storage may use disk. Reports contain aggregate counts, field and event names, platform and group labels. Small cells may still be sensitive.

## Input

- Required fields are `user_id,event_time,event_name`. Column names ignore case and surrounding spaces. Event values are case sensitive after trimming.
- Common aliases include `player_id` and `uid` for the player, `timestamp` and `date` for the time, and `event` and `action` for the event name. Repeat `--map FIELD=OriginalHeader` for custom columns. Quote the entire mapping if a header contains spaces.
- Optional columns are `event_id,platform,signup_date,amount,currency,variant`. If present, event_id must be globally unique. Identical normalized repeats are removed. Conflicts and empty IDs stop analysis. Without IDs repeated purchases count repeatedly. Session IDs do not identify purchases.
- Use ISO 8601 timestamps such as `2026-01-01T23:00:00Z`, a local date or time, or 10/13/16 digit Unix seconds/milliseconds/microseconds. `--tz +08:00` converts aware and Unix timestamps and interprets naive times as local. Default UTC. Use `--tz=-05:00` for negative offsets. There is no daylight saving adjustment. Dates including signup_date use YYYY-MM-DD. Equal timestamps follow CSV order.
- UTF-8 and UTF-8 BOM work by default. Other choices are `--encoding gb18030` or `--encoding utf-16`, `--delimiter tab` or `--delimiter semicolon`. Identifiers remain strings, including leading zeros.
- The default signup and payment labels are `signup` and `purchase`. Set `--signup` and `--purchase` to the exact values in your file. Supply only successful purchases for the chosen event, with nonnegative amounts in major units of one currency (up to two decimals). No currency conversion or refunds. Missing purchase amounts suppress monetary estimates. Check missing currency codes before setting `--currency USD`.
- For experiments, put a player's assigned arm in `variant` at first exposure. Use one experiment per file. Blank means no new assignment. The first known platform is used for platform grouping.

Example with alternate headers and event labels

```text
python -X utf8 analytics.py events "events.csv" --map user_id=account_id --map event_time=ts --signup register --purchase order_paid --tz +08:00 --currency CNY --funnel register level_1 order_paid --out "analysis-01"
```

## Observation and output

The default report spans the earliest through latest event date, inclusive. Select a subset with `--start` and `--end`. `--through YYYY-MM-DD` confirms coverage after the last event. It must be at least that late. Missing days count as inactive and the final day counts as complete. Check outages, incomplete days and prior history before interpreting a trend. Up to 3,660 days per report.

- DAU, WAU, MAU count distinct players with any non-signup event on the day or in the trailing 7 or 30 calendar days including that day. History before --start can contribute to rolling counts. Summary DAU, WAU and MAU are end-of-period values. Average DAU includes zero days. Filter passive events, bots, failed purchases and backfills upstream.
- In `--cohort auto`, the presence of signup events or signup_date selects registration cohorts. Signup_date and a recorded signup event must agree. Players with unknown registration remain in activity but are excluded from registration metrics. Without registration information, the engine uses each player's earliest observed day and flags this proxy. Force `--cohort signup` to fail instead, or `--cohort first_seen` to explicitly measure first appearance.
- D1, D7 and D30 measure an active event exactly that many calendar days after cohort entry. Each lag uses only window entrants observable through that day. Weekly cohorts start Monday. Combine counts before dividing. An empty denominator yields null. The CSV funnel by default counts new entrants → active on/after the cohort day → payer on/after the cohort day. A purchase itself is activity.
- A custom `--funnel X Y Z` counts unique players across the whole report interval reaching each ordered prefix. Unrelated events and other sessions may intervene. Each row advances at most one step. Overall rates divide by stage 1. Step rates divide by the previous stage. Lost players are the absolute step difference.
- Conversion, ARPU and ARPPU divide unique payers or gross receipts by the appropriate unique active or paying player count, within the selected interval. Monetary fields are unavailable when no purchase matches. Money is accumulated in integer cents. Percentage fields are 0–100, deltas use percentage points.
- `metrics.json` is the complete aggregate result. CSV files mirror summary, daily counts, retention, weekly cohorts, platform cohorts, funnel, value, experiment groups and segments where available. CSV labels beginning with spreadsheet formula characters are prefixed with an apostrophe. The standalone dashboard embeds the aggregates. Open it in a browser with JavaScript enabled, even when offline.

## Exploratory estimates

- Conversion experiments compare players first assigned inside the report interval, observed for a full `--ab-days` (default 7) × 24 hours starting at assignment. Only purchases from assignment up to but excluding the cutoff count. Crossovers and unobservable outcomes are excluded. The first group is the reference (lexical order or `--control A`). With two nonempty arms use a two-sided pooled z test or Fisher's exact test for expected cells under 5. The difference interval is the 95% Newcombe interval using Wilson scores. Check randomization, assignment integrity and repeated looks before making a decision.
- Value windows count D0, D0–6 and D0–29 independently among observed entrants. The exploratory 30-day projection scales the recent cohort's mean first-week spend by the mature cohort's 30-day / first-week total. Requires 30 entrants per cohort and positive mature first-week revenue. This assumes comparable acquisition and spending. It is a limited-horizon estimate, without out-of-sample validation.
- Near-term absence uses three snapshots T−14, T−7 and T at the report end T. Among players active in the preceding 28 days including each snapshot, group by recency (0–2, 3–7, 8–27 days) and frequency (1–3 or 4+ active days). Estimate no active event in the next 7 days, smoothing each group's rate toward the historical rate with weight 20. Validate the first snapshot on the second via Brier score versus the historical mean, then refit on both. Lower Brier is better. Requires 42 calendar days, at least 30 active users per historical snapshot and a current population. A single validation week is weak evidence.
- Behavior segments use deterministic three-cluster K-means on scaled log1p recency in days, active days and spend in cents when available. Requires 30 active players and three distinct feature profiles. Group IDs are local to each run. Only aggregate means and counts are reported.

## Original Relay simulation

To reproduce the original synthetic SQLite scenario and within-session day-zero tutorial funnel, use `python -X utf8 "SKILL/analytics.py" all --out "NEW_DIRECTORY"`. Open `NEW_DIRECTORY/report/dashboard.html`. To query a trusted Relay-format database, use `report --db "PATH" --out "NEW_DIRECTORY"`. These legacy reports use their own definitions, including a same-session day-zero path, role extraction outcomes and D1/D7 only. The modern demo adds simulated assignment and payment events and uses a cross-session funnel. Never supply unrelated databases or use --replace.
