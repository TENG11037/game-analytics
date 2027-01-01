"""CSV workflow, metrics, failure behavior and portable package checks."""

import argparse
import io
import json
import random
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import zipfile
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import analytics
import package_skill
from scripts import models, relay
from scripts.analysis import summarize
from scripts.ingest import ingest, local_us, offset

ROOT = Path(__file__).resolve().parent
HEADER = "user_id,event_time,event_name"
SAMPLE = ROOT / "assets" / "example.csv"


def options(*extra):
    p = argparse.ArgumentParser()
    relay.add_commands(p.add_subparsers(dest="operation"))
    return p.parse_args(["events", "events.csv", *extra])


def analyze(text, *extra):
    args = options(*extra)
    with closing(sqlite3.connect(":memory:")) as db:
        return summarize(db, ingest(db, io.StringIO(text), args), args)


def run_cli(*args, cwd, script=ROOT / "analytics.py"):
    return subprocess.run(
        [sys.executable, "-X", "utf8", "-B", script, *args],
        check=False,
        cwd=cwd,
        capture_output=True,
        encoding="utf8",
        timeout=60,
    )


class ImportTests(unittest.TestCase):
    def test_header_aliases_duplicates_and_offset(self):
        r = analyze(
            """Player_ID,time,action,price,currency,event_id
0001,2025-01-01T15:30:00Z,register,,,x
0001,2025-01-01T16:00:00Z,pay,0.10,CNY,y
0001,2025-01-01T16:00:00Z,pay,0.10,CNY,y
1,2025-01-02,pay,0.20,CNY,z""",
            "--purchase",
            "pay",
            "--signup",
            "register",
            "--tz",
            "+08:00",
        )
        self.assertEqual(r["input"]["duplicates"], 1)
        self.assertEqual(r["summary"]["active"], 2)
        self.assertEqual(r["summary"]["revenue"], 0.30)
        self.assertEqual(r["unknown_signup"], 1)
        self.assertEqual(r["retention"][0]["retention_pct"], 100)
        self.assertEqual(r["retention"][1]["retention_pct"], None)

    def test_disallow_conflicting_event_id(self):
        with self.assertRaisesRegex(ValueError, "line 3"):
            analyze(HEADER + ",event_id\nA,2026-01-01,a,1\nB,2026-01-01,a,1")

    def test_invalid_csv(self):
        invalid = [
            "",
            HEADER,
            HEADER + "\na,xxx,e",
            HEADER + "\n,2026-01-01,play",
            HEADER + "\na,2026-02-30,e",
            HEADER + "\na,2026-01-01,e,extra",
            HEADER + ",user_id\na,2026-01-01,e,x",
            HEADER + ",event_id\na,2026-01-01,e,",
            HEADER + ",signup_date\na,2026-01-01,e,2026-01-09",
            "a,b,c\nx,x,x",
            "player_id,uid,date,event\nx,y,2026-01-01,e",
        ]
        for text in invalid:
            with self.subTest(text=text), self.assertRaises(ValueError):
                analyze(text)

    def test_money(self):
        for bad in ("-1", "1.234", "NaN", "Inf", "abc", "1e999", "10000000000000"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "amount"):
                analyze(HEADER + ",amount\nu,2025-01-01,purchase," + bad)
        for code in ("EUR", ""):
            with self.assertRaisesRegex(ValueError, "currenc"):
                analyze(
                    HEADER
                    + ",amount,currency\nu,2025-01-01,purchase,1,USD\nv,2025-01-01,purchase,1,"
                    + code
                )
        r = analyze(HEADER + ",amount\nu,2025-01-01,purchase,1\nu,2025-01-02,purchase,")
        self.assertIsNone(r["summary"]["revenue"])
        self.assertEqual(r["summary"]["payers"], 1)
        self.assertEqual(r["summary"]["purchases"], 2)
        self.assertIn("missing_amount", r["warnings"])

    def test_unix_and_offset(self):
        for v in (
            "1704067200",
            "1704067200000",
            "1704067200000000",
            "2024-01-01T00:00:00Z",
            "2024-01-01T01:00:00+01:00",
            "2024-01-01T08:00:00",
        ):
            self.assertEqual(local_us(v, offset("+08:00")), 1704096000000000)
        for v in ("abc", "+14:01", "08:00", "-15:00"):
            with self.assertRaises(ValueError):
                offset(v)

    def test_explicit_mapping(self):
        r = analyze(
            "x;d;event_type\nabc;2026-04-01;go",
            "--delimiter",
            "semicolon",
            "--map",
            "user_id=x",
            "--map",
            "event_time=d",
        )
        self.assertEqual(r["summary"]["active"], 1)
        self.assertEqual(r["cohort"], "first_seen")
        with self.assertRaisesRegex(ValueError, "No signup"):
            analyze(HEADER + "\na,2025-01-01,play", "--cohort", "signup")


class MetricTests(unittest.TestCase):
    def test_deduplicated_activity_and_retention(self):
        r = analyze(SAMPLE.read_text(encoding="utf8"))
        self.assertEqual([x["dau"] for x in r["daily"][:3]], [2, 1, 0])
        self.assertEqual([x["eligible_players"] for x in r["retention"]], [3, 3, 2])
        self.assertEqual([x["returning_players"] for x in r["retention"]], [1, 1, 1])
        self.assertEqual([x["players"] for x in r["funnel"]], [3, 3, 1])
        self.assertEqual(r["summary"]["payers"], 1)
        self.assertEqual(r["summary"]["arppu"], 4.99)
        self.assertEqual(r["summary"]["conversion_pct"], 33.333333)
        for k in ("cohorts", "platforms"):
            for base in r["retention"]:
                for field in ("eligible_players", "returning_players"):
                    self.assertEqual(
                        sum(v[field] for v in r[k] if v["lag"] == base["lag"]), base[field]
                    )

    def test_rolling_counts_vs_independent_sets(self):
        rng = random.Random(473)
        start = date(2025, 12, 1)
        daily = [{j for j in range(88) if rng.random() < 0.09} for _ in range(88)]
        daily[0].add(1)
        daily[-1].add(2)
        text = (
            HEADER
            + "\n"
            + "\n".join(
                f"{j},{start + timedelta(days=i)},login"
                for i, users in enumerate(daily)
                for j in users
            )
        )
        for skip in (0, 5, 32):
            r = analyze(text, "--start", str(start + timedelta(days=skip)))
            for i, v in enumerate(r["daily"], skip):
                for width, key in ((1, "dau"), (7, "wau"), (30, "mau")):
                    self.assertEqual(
                        v[key], len(set().union(*daily[max(0, i - width + 1) : i + 1]))
                    )

    def test_registration_dates_and_unknown_players(self):
        r = analyze(
            HEADER + ",signup_date\nold,2026-01-06,login,2025-12-10\n"
            "new,2026-01-06,login,2026-01-06\nnew,2026-01-07,play,\nother,2026-01-07,play,"
        )
        self.assertEqual(r["summary"]["active"], 3)
        self.assertEqual(r["summary"]["new_players"], 1)
        self.assertEqual(r["unknown_signup"], 1)
        self.assertEqual(r["retention"][0]["returning_players"], 1)
        with self.assertRaisesRegex(ValueError, "Conflicting signup"):
            analyze(
                HEADER + ",signup_date\nu,2026-01-06,play,2026-01-05\nu,2026-01-07,play,2026-01-06"
            )

    def test_eligible_zero_and_explicit_end(self):
        text = HEADER + "\nx,2026-01-01,signup\nx,2026-01-02,login"
        r = analyze(text, "--through", "2026-01-31")
        self.assertEqual(len(r["daily"]), 31)
        self.assertEqual([x["retention_pct"] for x in r["retention"]], [100, 0, 0])
        r = analyze(text, "--end", "2026-01-01")
        self.assertIsNone(r["retention"][0]["retention_pct"])
        self.assertIsNone(r["summary"]["conversion_pct"])
        self.assertEqual(r["summary"]["active"], 0)
        for flag, value in (
            ("--start", "2025-12-01"),
            ("--end", "2026-01-31"),
            ("--through", "2026-01-01"),
        ):
            with self.assertRaises(ValueError):
                analyze(text, flag, value)

    def test_quiet_window_has_history_but_no_daily_activity(self):
        r = analyze(
            HEADER + "\nx,2026-01-01,login\nx,2026-01-19,login",
            "--start",
            "2026-01-02",
            "--end",
            "2026-01-09",
        )
        self.assertEqual([v["dau"] for v in r["daily"]], [0] * 8)
        self.assertEqual([v["wau"] for v in r["daily"]], [1] * 6 + [0, 0])
        self.assertEqual(r["summary"]["mau"], 1)
        self.assertIsNone(r["summary"]["conversion_pct"])
        self.assertIn("empty_window", r["warnings"])

    def test_funnel_order_and_repeat_steps(self):
        text = (
            HEADER
            + """
aa,2026-02-02,exit
aa,2026-02-01,open
aa,2026-02-01,open
bb,2026-02-01,exit
bb,2026-02-01,open
bb,2026-02-01,open
cc,2026-02-01,open
cc,2026-02-01,exit"""
        )
        f = analyze(text, "--funnel", "open", "open", "exit")["funnel"]
        self.assertEqual([r["players"] for r in f], [3, 2, 1])
        self.assertEqual(f[-1]["step_pct"], 50)
        self.assertAlmostEqual(f[-1]["overall_pct"], 100 / 3, 5)
        self.assertEqual(f[-1]["lost"], 1)

    def test_ab_exposure_crossover_and_censoring(self):
        text = (
            HEADER
            + """,variant
a,2026-01-01T06:00,login,A
a,2026-01-08T06:00,purchase,A
b,2026-01-01T06:00,purchase,
b,2026-01-01T07:00,login,B
c,2026-01-01T01:00,login,A
c,2026-01-01T02:00,purchase,B
d,2026-01-08T07:00,login,B
e,2026-01-01T06:00,login,A
e,2026-01-08T05:59,purchase,A"""
        )
        result = analyze(text, "--control", "B")["experiment"]
        self.assertEqual(result["excluded"], {"immature": 1, "crossover": 1})
        self.assertEqual(result["groups"][0]["variant"], "B")
        self.assertEqual([g["payers"] for g in result["groups"]], [0, 1])
        self.assertEqual(result["comparison"]["method"], "Fisher")
        self.assertEqual(result["comparison"]["delta_pp"], 50)

    def test_experiment_math(self):
        self.assertAlmostEqual(models.fisher(1, 10, 11, 14), 0.00275945618522, 10)
        x = models.experiment({"A": [100, 10], "B": [100, 20]}, None, {}, 7)["comparison"]
        self.assertEqual(x["method"], "z")
        self.assertEqual(x["delta_pp"], 10)
        self.assertAlmostEqual(x["p_value"], 0.04767038, 6)
        self.assertTrue(0 < x["ci95_pp"][0] < 10 < x["ci95_pp"][1])
        self.assertIsNone(models.experiment({"A": [0, 0], "B": [2, 1]}, None, {}, 7)["comparison"])
        self.assertIsNone(models.experiment({k: [1, 1] for k in "ABC"}, None, {}, 7)["comparison"])

    def test_value_prediction(self):
        c = models.ValueCurve()
        for _ in range(30):
            c.add(29, [(0, 200), (7, 400), (29, 200), (30, 500)])
            c.add(9, [(0, 100), (9, 500)])
        s = c.result(True)
        self.assertEqual([v["gross_per_signup"] for v in s["observed"]], [1.5, 1.5, 8])
        self.assertEqual(s["estimate"]["gross_per_signup_30d"], 4)
        self.assertIsNone(c.result(False)["estimate"])

    def test_inactivity_and_segments(self):
        risk = models.Inactivity(42)
        for _ in range(40):
            risk.add({27, 34, 41})
            risk.add({7, 14, 21})
        r = risk.result()
        self.assertTrue(r["available"])
        self.assertEqual(r["sample_sizes"], [80, 80, 80])
        self.assertLess(r["brier"], r["baseline_brier"])
        # Recent cell: 80 users, none absent. Oldest cell: 40 users, all absent.
        # Smoothing adds ten positive and ten negative pseudo-observations per cell.
        self.assertAlmostEqual(r["inactivity_pct"], 50 * (10 / 100 + 50 / 60), places=5)
        self.assertFalse(models.Inactivity(35).result()["available"])
        f = [(1, 31, 0), (30, 1, 0), (3, 21, 3000)] * 30
        groups = models.segments(f, True)
        self.assertEqual([g["players"] for g in groups], [30, 30, 30])
        self.assertEqual(groups, models.segments(f[::-1], True))
        self.assertEqual(models.segments([(1, 2, 0)] * 50, True), [])

    def test_original_sql_reconciliation(self):
        with tempfile.TemporaryDirectory() as tmp, closing(sqlite3.connect(":memory:")) as db:
            db.row_factory = sqlite3.Row
            original = {"seed": 55, "days": 43, "users_per_day": 9}
            analytics.generate(db, start=date(2025, 9, 1), **original)
            original_metrics = analytics.analyze(db, "2025-09-01", "2025-10-13")
            file = Path(tmp) / "simulated.csv"
            relay.synthetic_csv(file, analytics.generate, argparse.Namespace(**original))
            metrics = analyze(file.read_text(encoding="utf-8"))
            self.assertEqual(
                [r["dau"] for r in metrics["daily"]], [r["dau"] for r in original_metrics["daily"]]
            )
            for new, old in zip(metrics["retention"], original_metrics["retention"]):
                self.assertEqual(new["eligible_players"], old["eligible_players"])
                self.assertEqual(new["returning_players"], old["returning_players"])
            d30 = db.execute("""SELECT count(*),sum(exists(select 1 from sessions s
                where s.player_id=p.player_id and s.session_date=date(p.signup_date,'+30 days')))
                from players p where date(p.signup_date,'+30 days')<='2025-10-13'""").fetchone()
            self.assertEqual(
                tuple(d30),
                (
                    metrics["retention"][2]["eligible_players"],
                    metrics["retention"][2]["returning_players"],
                ),
            )


class WorkflowTests(unittest.TestCase):
    def test_gb18030_and_custom_purchase_label(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "order history.csv"
            f.write_text(
                "uid,timestamp,event,revenue,currency\nplayer-01,2026-08-08,payment_received,12.34,CNY",
                encoding="gb18030",
            )
            cmd = run_cli(
                "inspect", f, "--encoding", "gb18030", "--purchase", "payment_received", cwd=tmp
            )
            self.assertEqual(cmd.returncode, 0, cmd.stderr)
            self.assertEqual(json.loads(cmd.stdout)["matched_purchases"], 1)
            self.assertEqual(json.loads(cmd.stdout)["currency"], "CNY")

    def test_bad_rows_do_not_leave_output_or_replace_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "source.csv"
            f.write_text(HEADER + "\na,2026-01-01,login\nb,invalid,open", encoding="utf-8")
            result = run_cli("events", f, "--out", "invalid", cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("line 3", result.stderr)
            self.assertFalse((Path(tmp) / "invalid").exists())
            result = run_cli("events", SAMPLE, "--out", f, cwd=tmp)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("invalid,open", f.read_text(encoding="utf-8"))

    def test_aggregate_only_and_markup_escaping(self):
        private = "cannot-export-this-user"
        payload = "</script><h1>unsafe</h1>"
        text = HEADER + ",platform\n" + private + ",2026-01-01," + payload + ",=3+4"
        r = analyze(text)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            relay.export(r, folder)
            for f in folder.iterdir():
                self.assertNotIn(private, f.read_text(encoding="utf-8"))
            html = (folder / "dashboard.html").read_text(encoding="utf-8")
            self.assertNotIn(payload, html)
            self.assertIn("'=3+4", (folder / "platforms.csv").read_text(encoding="utf-8-sig"))
            raw = html.split('<script id="payload" type="application/json">')[1].split("</script>")[
                0
            ]
            self.assertEqual(json.loads(raw), r)

    def test_installable_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            skill = base / "skill folder" / "game-analytics"
            archive = base / "game-analytics.zip"
            package_skill.package(archive)
            with zipfile.ZipFile(archive) as z:
                self.assertIsNone(z.testzip())
                self.assertIn("SKILL.md", z.namelist())
                self.assertTrue(
                    all(
                        "build/" not in file
                        and file.endswith((".sql", ".py", ".md", ".html", ".csv", ".yaml"))
                        for file in z.namelist()
                    )
                )
                z.extractall(skill)
            entry = skill / "analytics.py"
            sample = skill / "assets" / "example.csv"
            cmd = run_cli("inspect", sample, cwd=tmp, script=entry)
            self.assertEqual(cmd.returncode, 0, cmd.stderr)
            self.assertEqual(json.loads(cmd.stdout)["events"], 13)
            for i in (1, 2):
                cmd = run_cli(
                    "demo",
                    "--out",
                    f"demo run {i}",
                    "--days",
                    "42",
                    "--users-per-day",
                    "5",
                    cwd=tmp,
                    script=entry,
                )
                self.assertEqual(cmd.returncode, 0, cmd.stderr)
                self.assertEqual(json.loads(cmd.stdout)["source"], "synthetic")
            for name in ("metrics.json", "dashboard.html", "synthetic_events.csv"):
                self.assertEqual(
                    (base / "demo run 1" / name).read_bytes(),
                    (base / "demo run 2" / name).read_bytes(),
                )
            result = run_cli("events", sample, "--out", "report", cwd=tmp, script=entry)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout)["summary"]["revenue"], 4.99)
            self.assertIn(
                'lang="en"', (base / "report" / "dashboard.html").read_text(encoding="utf-8")
            )
            again = run_cli("events", sample, "--out", "report", cwd=tmp, script=entry)
            self.assertNotEqual(again.returncode, 0)
            self.assertIn("Already exists", again.stderr)
            old = run_cli(
                "all",
                "--days",
                "8",
                "--users-per-day",
                "3",
                "--out",
                "legacy",
                cwd=tmp,
                script=entry,
            )
            self.assertEqual(old.returncode, 0, old.stderr)
            self.assertTrue((base / "legacy" / "report" / "dashboard.html").is_file())
            db = base / "legacy" / "game.db"
            original = db.read_bytes()
            cmd = run_cli(
                "report",
                "--db",
                db,
                "--out",
                "subset",
                "--end",
                "2025-09-03",
                cwd=tmp,
                script=entry,
            )
            self.assertEqual(cmd.returncode, 0, cmd.stderr)
            self.assertEqual(original, db.read_bytes())
            self.assertEqual(
                len(json.loads((base / "subset" / "metrics.json").read_bytes())["daily"]), 3
            )


if __name__ == "__main__":
    unittest.main()
