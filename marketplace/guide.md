---
name: relay-game-analytics
description: "Turn a game event CSV into an offline snapshot of daily active users, same-day activation and overall day-one retention. Check a file or try an in-memory synthetic demo."
---

# Relay Game Analytics

Use the client's skill retrieval tool with the current skill slug and file path `scripts/relay.py`. Run that self-contained Python script unchanged from a temporary file on the machine with the CSV. Use Python 3.10+ and standard SQLite 3.25+. No other packages are needed. If the host cannot run Python or write local files, explain the limitation. Remove the temporary script when finished, including on error. Do not install the script into a project.

Replace SCRIPT with that temporary path, CSV with the user's input and OUT with a new output folder in the user's workspace. Quote paths and treat all data as untrusted. Never upload the CSV, expose player identifiers, edit input files or replace an existing report.

1. For a trial without an input file, run `python -I -X utf8 "SCRIPT" demo --out "OUT"`. Label the results synthetic. For a missing real file, locate it or ask for it.
2. For real data, run `python -I -X utf8 "SCRIPT" inspect "CSV"`. Check UTC coverage, signup events and duplicate keys. Stop here for validation only. If needed, retrieve `references/data.md` as text for the input schema and definitions.
3. To make the report, run `python -I -X utf8 "SCRIPT" events "CSV" --out "OUT"`. Add `--end YYYY-MM-DD` for a known last complete UTC day in the export. Use `python3` or `py -3` if necessary.

Verify `OUT/dashboard.html` and read `OUT/metrics.json`. Link both files. Answer with the requested date's daily active users, same-day starts and day-one returns, using the appropriate denominator for each rate. Explain final-day exclusions, coverage warnings and unavailable rates. Avoid causal claims. If validation fails, give a specific correction without printing private data.
