# Input and counting rules

Use a UTF-8, comma-separated file with a header and one row per event. Required field names and the event label `signup` are case sensitive. Spaces at the ends of values are ignored. A byte order mark is fine.

| Column | Meaning |
| --- | --- |
| `user_id` | A stable, pseudonymous player identifier. |
| `event_time` | ISO calendar date or timestamp, for example `2026-01-01T10:00:00Z`. A timezone offset is converted to UTC. A missing timezone means UTC. |
| `event_name` | Use `signup` for registration. Any other event counts as activity. Remove passive tracking and test accounts first. |
| `event_id` | Optional stable event key. Populate every row if present. Repeated keys must match on player, normalized time and event name. |

Extra columns are ignored, including when checking duplicate events. Without event IDs each input row counts as an event. Activity and retention still count distinct players. Ties in timestamps are ordered by CSV row, so prefer precise timestamps.

## Coverage

The report starts on the first recorded UTC date. It ends on the last recorded UTC date unless you select an earlier complete date with `--end`. Choose an export of complete days. A gap means zero observed events and may indicate missing data. Reports support up to 3,660 calendar days and must fit in memory. The inspect command checks the entire file, including rows after the report cutoff.

## Metrics

- **Daily active users** counts distinct players with at least one non-signup event per UTC date. Players without an observed signup can still be active.
- **Activation** counts players with a non-signup event after their first recorded signup on that same UTC day. Divide by all distinct signups in the report.
- **Day 1 retention** counts players active on the UTC date immediately following their first recorded signup. Divide by signups strictly before the end date. A player can return on day 1 even without activity on signup day. Players who never registered in this file do not enter either denominator.
- **Unavailable** means there is no eligible denominator. The JSON uses `null` for unavailable rates and percentages on a 0 to 100 scale for observed rates.

Run locally in a trusted environment. Reports contain aggregate counts. Small counts can still be sensitive. A connected agent has its own data handling policies.
