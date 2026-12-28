# Relay — Game Telemetry Analytics / 游戏数据分析

**AI-assisted personal learning project. All data are deterministic synthetic simulation data.**
**AI 辅助个人练习项目：所有数据均为可复现的模拟数据，不代表真实用户、真实游戏或商业效果。**

A small extraction-arena analytics project from event logs to metric tables and an offline dashboard. It focuses on practical Python, SQLite and SQL rather than a large framework. The simulated game has three fictional roles: scout, guardian, runner. No real accounts or commercial data are collected.

## What it demonstrates / 实现内容

- Python 3 standard-library pipeline: generate, validate, analyze and export synthetic player/session/event/raid data.
- SQLite relational modeling, indexed joins, recursive date spine, CTEs, `EXISTS`, de-duplication and cohort grouping.
- DAU vs. sessions, eligible-denominator D1/D7 retention, weekly cohorts, day-0 tutorial funnel, role extraction outcomes and platform retention segmentation.
- Responsive, offline HTML/SVG dashboard and CSV/JSON metric exports; no JS packages, CDN or API keys.
- Eight reproducible unit/integration checks for data correctness and edge cases.

## Quick start / 快速运行

Python **3.10+**, no third-party dependencies. From project root:

```bash
python analytics.py all --out build
python -m unittest test_metrics -v
```

Open `build/report/dashboard.html` in a browser. Example outputs are already included in this repository’s root; opening `dashboard.html` works even without Python. To generate another independent scenario:

```bash
python analytics.py all --out build2 --seed 123 --days 56 --users-per-day 85
```

Separate generation and reporting commands:

```bash
python analytics.py generate --db build3/game.db --seed 42
python analytics.py report --db build3/game.db --out build3/report
python analytics.py report --db build3/game.db --start 2025-09-08 --end 2025-09-28 --out build3/subset
```

The CLI refuses to overwrite an existing simulation DB unless `--replace` is explicitly passed. Only regenerate project-owned data. `--replace` deletes and recreates the chosen DB. Reports never write the source DB. Dates use `YYYY-MM-DD` and must lie within the simulated observation horizon.

## Architecture / 数据结构

```text
Seeded Python generator
       │
       ▼
SQLite  players ──< sessions ──< events / raids
       │
       ▼
SQL metric queries (six independent .sql files in the root)
       │
       ▼
metrics.json + six CSV tables + dashboard.html
```

| Table | Grain | Important fields |
|---|---|---|
| `players` | one simulated sign-up | player_id, signup_date, platform, region |
| `sessions` | one session | session_id, player_id, session_date, minutes |
| `events` | one milestone within a session | event_id, session_id, event_minute, event_type |
| `raids` | one finished simulated raid | raid_id, session_id, role, extracted |
| `dataset_meta` | one configuration value | seed, start/end date, source |

Foreign keys protect the relationships. SQL indexes support joins by date and player. The synthetic generator uses explicit start/end dates, seeded pseudo-random numbers, role outcome probabilities, and a decaying activity probability; parameters are demonstrative assumptions, not inferred from real users. The report range is a complete-day observation window.

## Metric definitions / 指标口径

| Metric | Formula / denominator | Important caveat |
|---|---|---|
| DAU / 日活 | distinct users with ≥1 session per UTC day | repeat sessions count once; calendar includes zero-activity days |
| Sessions / 会话数 | count session rows, per day; mean minutes per recorded session | not unique users |
| D1 / D7 retention | sign-ups with a session exactly on signup + 1 / 7 days, divided by eligible sign-ups | eligible only when the target date is within the observation window; **not rolling retention**; repeat target-day sessions do not duplicate users |
| Weekly cohorts | group signup dates to Monday; compute eligible D1/D7 counts independently | a partial last cohort may have fewer eligible members; use counts rather than averaging rates |
| Day-0 tutorial funnel | unique signup users → day-0 session → start → completion → raid entered | progression requires milestone records with non-decreasing minute offsets within one session; percentages share total signups denominator; no cross-session tutorial tracking |
| Role extraction | successful outcomes / recorded finished raids by role | counts finished simulated raids, not unique players; selection, skill and assumptions confound balance comparisons |
| Platform D7 | same D7 definition, grouped by recorded player platform | observational segmentation, not proof of a platform effect |

### Why eligible denominators matter / 为什么必须处理观察截尾

If observation ends on September 10, a player who signs up September 9 can be included in D1 but not D7. Counting that player as a D7 non-returner would bias the rate down. For a weekly cohort, sum the actual eligible counts before dividing; do not average daily percentages with unequal denominators.

If a player makes three sessions on D1, that produces three session records but only one returning player. Tests cover both traps explicitly.

## Sample simulation results / 模拟结果示例

From `python analytics.py all --out build --seed 42` (42 days, base 70 signups/day):

- 3,296 simulated signup records.
- D1 exact-day retention: **1,531 / 3,216 = 47.61%**.
- D7 exact-day retention: **264 / 2,742 = 9.63%**.
- Day-0 tutorial completion: **2,043 / 3,296 = 61.98%**; first valid raid entry: **1,779 / 3,296 = 53.97%**.
- Role outcomes among finished simulated raids: guardian 2,410/4,671; runner 2,786/4,604; scout 2,546/4,529.

These are simulated metrics, not measured business results. One next analytical question is why the tutorial-completion-to-raid step loses 264 of the 2,043 eligible stage participants. Hypotheses such as UI friction would require real event data or a controlled experiment; the synthetic model cannot validate them.

## Tests / 测试与面试准备

Eight tests use small deterministic fixture datasets for DAU/session duplication, zero-day handling, D1/D7 right-censoring, weighted cohort aggregation, out-of-order/cross-session funnel exclusion, role outcomes, invalid date windows, reproducibility and output generation.

Run `python -m unittest test_metrics -v`. Try altering seed, sample size and date range; explain the resulting changes. For a resume or interview, describe what you can independently explain and identify AI assistance honestly. Suggested learning exercises:

1. Read `retention.sql`, replace lag 7 with lag 3, and add an appropriate fixture assertion.
2. Explain why `COUNT(DISTINCT player_id)` is different from `COUNT(*)` and why a zero-day date spine is needed.
3. Add funnel step-to-step conversion as a report column without changing the signup-denominator rate.
4. Add a day-0 tutorial-completion vs. D7 retention segmentation and explain confounding, then consider a controlled experiment.

## Limitations / 局限性

- Only the first onboarding path has tutorial/entry/finish event logs; later outcomes use the separate raids table. Event times are simulated minute offsets, not full production timestamps; no late-arrival, timezone conversion, or session stitching logic. Real telemetry requires those validation rules.
- The tutorial funnel is intentionally within-session and day-0 only; an actual cross-session journey would require a different metric definition and data reconciliation.
- Outcome comparisons are descriptive. This project does not claim to estimate causality, monetization, production reliability or commercial scale.
- The dashboard is an offline snapshot, not an interactive production BI service.

## Portfolio acknowledgement / 作品说明

Developed as a small AI-assisted portfolio learning exercise; independently run, review, modify and understand the code before discussing it in an interview. Do not represent this example as a commercial game's dataset or claim simulated numbers as a real improvement.


**GitHub layout:** SQL, sample reports and tests are in this repository’s root to simplify direct web upload. Generated reports still go to build/report. The metric implementation and definitions are unchanged.
