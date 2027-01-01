"""Behavior checks for the free CLI and both portable archives."""

import csv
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

import package_skill
from scripts import relay

ROOT = Path(__file__).resolve().parent
HEAD = "user_id,event_time,event_name\n"


def analyze(body, end=None):
    with closing(sqlite3.connect(":memory:")) as db:
        info = relay.ingest(db, io.StringIO(body))
        return info, relay.measure(db, info, end)


class CountingTests(unittest.TestCase):
    def test_hand_counted(self):
        info, r = analyze((ROOT / "assets/example.csv").read_text(encoding="utf-8"))
        self.assertEqual(info["events"], 7)
        self.assertEqual([row["dau"] for row in r["daily"]], [1, 2])
        self.assertEqual(r["activation"], {"signups": 3, "started": 2, "percent": 66.666667})
        self.assertEqual(r["day_one"], {"eligible": 2, "returned": 1, "excluded": 1, "percent": 50.0})

    def test_single_day(self):
        _, r = analyze(HEAD + "a,2026-01-01,signup\na,2026-01-01,play\n")
        self.assertIsNone(r["day_one"]["percent"])
        self.assertEqual(r["activation"]["percent"], 100)
        self.assertTrue(r["warnings"])

    def test_zero_is_observed(self):
        _, r = analyze(HEAD + "a,2026-01-01,signup\nb,2026-01-02,play\n")
        self.assertEqual(r["day_one"]["percent"], 0)
        self.assertEqual(r["activation"]["percent"], 0)

    def test_missing_signups(self):
        _, r = analyze(HEAD + "a,2026-01-01,play\na,2026-01-02,play\n")
        self.assertEqual(r["daily"][1]["dau"], 1)
        self.assertIsNone(r["activation"]["percent"])
        self.assertIsNone(r["day_one"]["percent"])
        self.assertTrue(r["warnings"])

    def test_offset_converted_before_counting(self):
        _, r = analyze(HEAD + "a,2026-01-02T00:30:00+01:00,signup\na,2026-01-02T00:00:00Z,play\n")
        self.assertEqual(r["day_one"]["percent"], 100)
        self.assertEqual(r["activation"]["percent"], 0)

    def test_file_order_only_breaks_ties(self):
        _, r = analyze(
            HEAD + "a,2026-01-01T10:00,play\na,2026-01-01T10:00,signup\n"
            "b,2026-01-01T11:00,play\nb,2026-01-01T10:00,signup\n"
            "b,2026-01-02,signup\nb,2026-01-02,play\nb,2026-01-02,play\n"
        )
        self.assertEqual(r["signups"], 2)
        self.assertEqual(r["activation"]["started"], 1)
        self.assertEqual(r["day_one"]["returned"], 1)
        self.assertEqual(r["daily"][-1]["dau"], 1)

    def test_gaps_and_cutoff(self):
        rows = HEAD + "a,2026-01-01,signup\na,2026-01-03,play\nb,2026-01-04,signup\n"
        _, r = analyze(rows, "2026-01-03")
        self.assertEqual([v["dau"] for v in r["daily"]], [0, 0, 1])
        self.assertEqual(r["events"], 2)
        self.assertEqual(r["day_one"]["percent"], 0)
        self.assertTrue(r["warnings"])
        for end in ("2026-01-05", "2026-01-00", "2025-12-31", "bad"):
            with self.assertRaises(ValueError):
                analyze(rows, end)

    def test_duplicate_ids(self):
        rows = HEAD.strip() + ",event_id\na,2026-01-01,signup,e1\na,2026-01-01T00:00Z,signup,e1\n"
        info, r = analyze(rows)
        self.assertEqual((info["duplicates"], r["events"]), (1, 1))
        for extra in ("a,2026-01-01,play,e1\n", "b,2026-01-01,signup,e1\n", "a,2026-01-01,play,\n"):
            with self.assertRaises(ValueError):
                analyze(rows + extra)

    def test_invalid_input(self):
        for bad in (
            "",
            HEAD,
            "event_name,user_id\nplay,a\n",
            HEAD.strip() + ",user_id\n",
            HEAD + "wrong\n",
            HEAD + "a,2026-02-29,play\n",
            HEAD + "a,2026-02-01T19:08:00+00:99,play\n",
            HEAD + "a,2026-01-01,\n",
            HEAD + "a,2000-01-01,signup\nb,2020-01-01,play\n",
        ):
            with self.subTest(data=bad), self.assertRaises(ValueError):
                analyze(bad)

    def test_randomized_oracle(self):
        rng = random.Random(91)
        for _ in range(20):
            start = date(2026, 1, 1)
            rows = [
                (rng.randrange(20), rng.randrange(12), rng.choice(["signup", "play", "level"]))
                for _ in range(160)
            ]
            buf = io.StringIO()
            writer = csv.writer(buf)
            writer.writerow(relay.REQUIRED)
            joins, active, marks = {}, {}, {}
            for seq, (uid, day, event) in enumerate(rows):
                writer.writerow([uid, start + timedelta(days=day), event])
                if event == "signup":
                    joins[uid] = min(joins.get(uid, (99, 0)), (day, seq))
                else:
                    active.setdefault(day, set()).add(uid)
                    marks[uid, day] = seq
            _, r = analyze(buf.getvalue())
            self.assertEqual(
                [row["dau"] for row in r["daily"]], [len(active.get(day, set())) for day in range(12)]
            )
            self.assertEqual(
                r["activation"]["started"],
                sum(marks.get((u, d), -1) > seq for u, (d, seq) in joins.items()),
            )
            self.assertEqual(
                r["day_one"]["returned"],
                sum(u in active.get(d + 1, set()) for u, (d, _) in joins.items()),
            )
            self.assertEqual(r["day_one"]["eligible"], sum(d < 11 for d, _ in joins.values()))


class PackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name)

    def cli(self, script, *args, fail=False):
        p = subprocess.run(
            [sys.executable, "-X", "utf8", script, *args],
            cwd=self.tmp,
            capture_output=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(p.returncode != 0, fail, p.stderr)
        return p.stderr if fail else json.loads(p.stdout)

    def test_parity_and_allowlist(self):
        for market in (True, False):
            archive = self.tmp / f"build {market}.zip"
            package_skill.package(archive, market)
            retry = self.tmp / f"retry {market}.zip"
            package_skill.package(retry, market)
            self.assertEqual(archive.read_bytes(), retry.read_bytes())
            with self.assertRaises(FileExistsError):
                package_skill.package(archive, market)
            folder = self.tmp / f"extract {market}"
            with zipfile.ZipFile(archive) as z:
                self.assertIsNone(z.testzip())
                expected = {"scripts/relay.py", "SKILL.md", "references/data.md"}
                if not market:
                    expected |= {
                        "assets/example.csv",
                        "analytics.py",
                        "agents/openai.yaml",
                        "scripts/__init__.py",
                    }
                self.assertEqual(set(z.namelist()), expected)
                z.extractall(folder)
                self.assertEqual(
                    z.read("scripts/relay.py").decode(),
                    (ROOT / "scripts/relay.py").read_text(encoding="utf-8"),
                )
                if market:
                    script = self.tmp / "isolated program.py"
                    script.write_bytes(z.read("scripts/relay.py"))
                else:
                    script = folder / "analytics.py"
            out = self.tmp / f"output {market}"
            self.cli(script, "demo", "--out", out)
            self.assertEqual({x.name for x in out.iterdir()}, {"metrics.json", "dashboard.html"})
            for name in ("metrics.json", "dashboard.html"):
                self.assertEqual(
                    (out / name).read_text(encoding="utf-8"),
                    (ROOT / "examples/demo" / name).read_text(encoding="utf-8"),
                )
            self.assertIn("already exists", self.cli(script, "demo", "--out", out, fail=True))
            sample = ROOT / "assets/example.csv"
            self.assertEqual(self.cli(script, "inspect", sample)["players"], 3)
            self.assertEqual(
                self.cli(script, "events", sample, "--out", self.tmp / f"report {market}")["day_one"][
                    "percent"
                ],
                50,
            )
            for flag in ("--funnel", "--purchase", "--control", "--ab-days", "--currency"):
                self.cli(script, "events", sample, flag, "value", fail=True)

    def test_privacy(self):
        src = self.tmp / "private.csv"
        src.write_text(
            HEAD.strip() + ",detail\nprivate-id,2026-01-01,signup,secret-value\n"
            "private-id,2026-01-02,</script>,secret-value\n",
            encoding="utf-8-sig",
        )
        before = src.read_bytes()
        out = self.tmp / "report"
        info = self.cli(ROOT / "analytics.py", "inspect", src)
        data = self.cli(ROOT / "analytics.py", "events", src, "--out", out)
        self.assertEqual(before, src.read_bytes())
        full = str(info) + str(data) + "".join(x.read_text(encoding="utf-8") for x in out.iterdir())
        for token in ("private-id", "secret-value", "</script>", "http://", "https://"):
            self.assertNotIn(token, full)
        src.write_text(HEAD + "private-id,invalid-private,play\n", encoding="utf-8")
        self.assertNotIn("private", self.cli(ROOT / "analytics.py", "inspect", src, fail=True))


if __name__ == "__main__":
    unittest.main()
