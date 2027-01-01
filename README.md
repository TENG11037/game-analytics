# Relay · Game Analytics

Turn a game event CSV into an **offline dashboard** for player activity, retention, conversion, and revenue. Run it from the command line or ask a coding agent to analyze a file with the `game-analytics` skill.

Relay uses Python 3.10+ and SQLite from the standard library. It runs locally without an API key, a database server, or third-party packages.

[Quick start](#quick-start) · [CSV template](assets/example.csv) · [Agent setup](#use-as-an-agent-skill) · [Metric definitions](references/data.md) · [Demo results](examples/demo/metrics.json)

![Relay dashboard showing daily active players, new signups, and the tutorial funnel for a synthetic game](examples/preview.png)

## Quick start

```bash
git clone https://github.com/TENG11037/game-analytics.git
cd game-analytics
python -X utf8 analytics.py demo --out relay-demo
```

Open **`relay-demo/dashboard.html`** in a browser. Switch between DAU, WAU, MAU, and gross revenue. Hover over the chart or use the arrow keys to explore daily values. In the funnel, choose **Step** to see conversion from the preceding stage.

To skip setup, [download the standalone demo HTML](https://raw.githubusercontent.com/TENG11037/game-analytics/main/examples/demo/dashboard.html), save it as `dashboard.html`, and open the saved file with JavaScript enabled. All demo data is synthetic.

### What the demo shows

The default run simulates **47,911 events from 6,596 signups** over 84 days with seed 42.

| Question | Result | How to read it |
| --- | --- | --- |
| How many players came back on day 7? | [544 of 6,059 (8.98%)](examples/demo/retention.csv) | The other 537 signups had less than seven days of follow-up. |
| Where did the most players drop out? | [1,418 during the tutorial](examples/demo/funnel.csv) | Of 5,410 starters, 3,992 completed it. The step conversion was 73.79%. |
| What share of active players paid? | [852 of 6,531 (13.05%)](examples/demo/summary.csv) | The denominator includes everyone active in the period, counted once. |

The tutorial loss identifies a place to investigate. In a real game, first check that completion events arrive on every platform, then compare individual tutorial steps. The demo alone cannot explain why players left.

## Analyze your own CSV

Start with the [13-row example](assets/example.csv). Replace the path in both commands with your own file when ready.

```bash
python -X utf8 analytics.py inspect assets/example.csv
python -X utf8 analytics.py events assets/example.csv --out relay-report --funnel signup session_start purchase
```

`inspect` shows the matched columns, date range, event frequencies, duplicate count, and purchase coverage. `events` writes an interactive `dashboard.html`, aggregate `metrics.json`, and individual CSV tables. Use a new output directory for each run.

Each row represents one event. Only three columns are required.

```csv
user_id,event_time,event_name
p01,2026-01-01T08:00:00Z,signup
p01,2026-01-01T08:03:00Z,session_start
p01,2026-01-02T11:00:00Z,session_start
```

| Optional fields | Purpose |
| --- | --- |
| `event_id` | Remove repeated events. Conflicting rows with the same ID stop the import. |
| `signup_date`, `platform` | Group players by registration week and first recorded platform. |
| `amount`, `currency` | Calculate gross revenue, ARPU, ARPPU, and cumulative spend per new player. Use one currency per file. |
| `variant` | Compare purchase conversion after assignment to an experiment. Supply one experiment per file. |

For custom logs, match field names with `--map user_id=account_id` and event labels with `--signup register --purchase order_paid`. Use `--tz +08:00` to change the calendar boundary from UTC. If the latest day is incomplete, set `--end YYYY-MM-DD` to the last complete day. See [input formats and options](references/data.md#input).

**Privacy.** The CLI processes files locally. Reports omit raw player IDs but retain event names, platform labels, group names, and aggregate counts. Review small groups and labels before sharing. If you use an agent, its own file access and data policies also apply.

## Use as an agent skill

From a fresh clone, build the portable ZIP and install the skill for the current Codex user.

```bash
python -X utf8 package_skill.py --install
```

To build only, run `python -X utf8 package_skill.py`. The output is `dist/game-analytics.zip`. The installer leaves existing archives and installations untouched. Use `--out` with a new archive path to build another copy.

For manual setup, extract the ZIP into one of the directories below. [SKILL.md](SKILL.md) should be directly inside `game-analytics/`, alongside the bundled scripts, SQL, and assets.

| Agent | Skill directory | How to invoke |
| --- | --- | --- |
| [Codex](https://developers.openai.com/codex/skills/) | `~/.agents/skills/game-analytics/` | `$game-analytics` |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/game-analytics/` | `/game-analytics` |
| [Cursor](https://cursor.com/docs/context/skills) | `.cursor/skills/game-analytics/` in your project | Select the skill in the agent. |

Try these prompts in a new session.

> $game-analytics Run the synthetic demo and show me which tutorial step loses the most players. Include the counts and the step conversion rate.

> $game-analytics Inspect events.csv, flag any gaps in tracking, and generate an offline report. Compare D7 retention by platform and explain who qualifies for the denominator.

## Metric choices

- **Activity.** DAU, WAU, and MAU count distinct players over trailing 1, 7, and 30 calendar days. Every event except signup counts as activity. Filter passive notifications and system events before importing. Missing days count as zero.
- **Retention.** D1, D7, and D30 measure returns on the exact target day. Each lag has its own eligible population. Without registration data, Relay labels the cohorts as first seen.
- **Funnels.** A custom funnel follows each player's events in time order across sessions. Each player counts once per stage. Without a custom path, the report follows new players through activation and payment.
- **Experiments.** For two eligible arms, Relay reports the conversion difference in percentage points, a 95% confidence interval, and a two-sided test. Check randomization and exclusions before attributing an effect to the treatment.
- **Exploratory models.** The report includes behavioral clusters, a 30-day revenue estimate, and a seven-day inactivity forecast when enough data is available. The forecast includes a time-based validation score against a historical baseline. A week of inactivity does not establish permanent churn.

See [the metric reference](references/data.md) for formulas, eligibility rules, and model limits.

## Development and verification

```bash
python -m unittest discover -v
```

The tests compare event metrics against SQLite queries and independent rolling counts. They also cover duplicate payments, out-of-order events, observation cutoffs, experiment exclusions, and the CLI inside a freshly extracted ZIP.

| Component | Responsibility |
| --- | --- |
| [analytics.py](analytics.py) | Command entry point and seeded game simulation |
| [scripts/ingest.py](scripts/ingest.py) | CSV validation, timestamps, deduplication, and temporary SQLite storage |
| [scripts/analysis.py](scripts/analysis.py) | Player-level aggregation, rolling activity, retention, and funnels |
| [scripts/models.py](scripts/models.py) | Statistical tests, segmentation, and exploratory forecasts |
| [scripts/relay.py](scripts/relay.py) | Event generation, report assembly, and export |

### Original SQLite simulator

Run `python analytics.py all --out build` to reproduce the original 42-day scenario. Open `build/report/dashboard.html`. The [original SQL funnel](funnel.sql) requires the tutorial steps to occur in the same session on signup day. The CSV demo uses an ordered path across sessions, so the results answer different questions.

See the [SQLite walkthrough](references/sqlite.md) for the schema, sample queries, and original benchmarks. The [project walkthrough](INTERVIEW_NOTES.md) explains three edge cases using the small CSV.

Relay is an AI-assisted portfolio project. All bundled event data, revenue, and experiment results come from simulations.
