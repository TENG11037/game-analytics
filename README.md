# Relay Game Analytics

**Free edition** · How many players were active today? How many started playing after signup? How many came back the next day?

Turn one game event CSV into an offline report with a daily activity chart, a two-step activation funnel and overall day-one retention. Run it yourself or use it as an agent skill. Python 3.10+ and the standard SQLite 3.25+ module are all you need.

[Use free on Agensi](https://www.agensi.io/skills/relay-game-analytics) · [CSV template](assets/example.csv) · [Agent setup](#agent-setup) · [Counting rules](references/data.md) · [Sample results](examples/demo/metrics.json)

![Relay's free player snapshot with daily activity and eligible return counts](examples/preview.png)

## Try it in one minute

```bash
git clone https://github.com/TENG11037/game-analytics.git
cd game-analytics
python -X utf8 analytics.py demo --out relay-demo
```

Open `relay-demo/dashboard.html` in a browser. It works offline with JavaScript disabled. Expand **View daily counts** for the numbers behind the chart. To skip setup, [download the standalone demo report](https://raw.githubusercontent.com/TENG11037/game-analytics/main/examples/demo/dashboard.html) and open the saved file locally.

The demo generates 4,114 synthetic events over 14 days. It has 321 active players on June 14. Of 1,471 signups, 1,214 started playing on their signup day. Only 1,303 had time to return the next day, and 502 did. That makes day-one retention **38.5%**. The 168 final-day signups have no follow-up yet.

## Use your own data

Use a UTF-8 CSV containing one event per row.

```csv
user_id,event_time,event_name
p01,2026-01-01T08:00:00Z,signup
p01,2026-01-01T08:03:00Z,session_start
p01,2026-01-02T15:00:00Z,session_start
```

Run both commands with the [seven-row example](assets/example.csv), then replace the example path with your own file. Choose a new output folder for each run.

```bash
python -X utf8 analytics.py inspect assets/example.csv
python -X utf8 analytics.py events assets/example.csv --out relay-report
```

The example has two daily active players on January 2, two of three signups activated and one of two eligible players returned on day one. The report folder contains an HTML snapshot and aggregate `metrics.json`. The input stays untouched.

| Question | How Relay counts it |
| --- | --- |
| Who was active? | Each player with a non-signup event counts once per UTC date. |
| Who started playing? | Players who recorded activity after their first signup on the same UTC date, divided by all signups. |
| Who returned? | Players active on the very next UTC date, divided by signups with that day in the report. |

Use the exact event name `signup`. Without it, daily activity is still available and both rates are marked unavailable. Remove passive system events first. Include `event_id` for duplicate checks. Use `--end YYYY-MM-DD` to exclude an incomplete final day. Review missing dates before treating a zero as inactivity. See [input and metric details](references/data.md).

## Agent setup

### Use a connected agent

Open [Relay Game Analytics on Agensi](https://www.agensi.io/skills/relay-game-analytics) and follow **Connect your agent**. The free listing uses the same analysis script as this repository. Choose an agent that can run Python and write local files. To try it without sharing a player log, ask the agent to run the built-in demo.

> Use Relay Game Analytics to run the synthetic demo. Show last-day DAU and day-one retention. How many signups were excluded, and why? Link the offline report.

### Install locally

From a fresh checkout, build and install the skill for the current Codex user.

```bash
python -X utf8 package_skill.py --install
```

For a portable ZIP, run `python -X utf8 package_skill.py` without the install flag. Extract `dist/game-analytics.zip` into a folder named `game-analytics` in your agent's skills directory. Existing archives and installed skills stay intact. Choose a new archive with `--out` if needed.

> Use $game-analytics to inspect events.csv and make a player snapshot. How many signups had a chance to return on day one?

## Edition scope

This repository contains the free edition. It includes CSV validation, daily activity, signup-day activation and overall day-one retention. Longer-term cohort analysis, configurable funnels, monetization, experiments and player segments belong to Relay Pro, a separate edition in development. Earlier development snapshots had a broader command set. The free commands and output schema above apply to the current version.

**Privacy.** The analysis runs in memory and makes no network requests. Use pseudonymous player identifiers. Reports omit raw identifiers and event labels. A connected agent may have its own data policies. Review small counts before sharing.

## Verification

```bash
python -m unittest discover -v
```

Tests cover eligibility, date boundaries, event ordering, input safety and both packaged entry points. The marketplace build uses the same Python file and runs independently of the repository.
