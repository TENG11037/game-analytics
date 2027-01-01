import sqlite3
import tempfile
from datetime import date
from pathlib import Path
import unittest

from analytics import create_schema, generate, run_query, analyze, connect, export


class FixtureTests(unittest.TestCase):
    def setUp(self):
        self.db=sqlite3.connect(":memory:")
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        create_schema(self.db)
        self.db.executemany("INSERT INTO dataset_meta VALUES (?,?)",[("start_date","2025-01-01"),("end_date","2025-01-08"),("seed","42"),("source","synthetic_demo_only")])
        self.db.executemany("INSERT INTO players VALUES (?,?,?,?)",[
            (1,"2025-01-01","pc","asia"),(2,"2025-01-01","pc","asia"),
            (3,"2025-01-07","console","asia"),(4,"2025-01-08","console","asia"),(5,"2025-01-02","pc","asia")])
        self.db.executemany("INSERT INTO sessions VALUES (?,?,?,?)",[
            (1,1,"2025-01-01",10),(2,2,"2025-01-01",20),(3,1,"2025-01-02",12),(4,1,"2025-01-02",8),
            (5,1,"2025-01-08",10),(6,3,"2025-01-07",9),(7,3,"2025-01-08",9),(8,5,"2025-01-02",12),(9,2,"2025-01-01",5)])
        self.db.executemany("INSERT INTO events VALUES (?,?,?,?)",[
            (1,1,0,"tutorial_start"),(2,1,1,"tutorial_complete"),(3,1,2,"raid_enter"),(4,1,3,"raid_finish"),
            (5,2,2,"tutorial_start"),(6,2,1,"tutorial_complete"), # wrong order doesn't count
            (7,9,4,"tutorial_complete"), # completion in a different session doesn't count
            (8,6,0,"tutorial_start"),(9,6,2,"tutorial_complete"),(10,6,1,"raid_enter"), # raid too early
            (11,3,0,"tutorial_start"),(12,3,1,"tutorial_complete"),(13,3,2,"raid_enter")]) # day 1 not day 0
        self.db.executemany("INSERT INTO raids VALUES (?,?,?,?)",[(1,1,"scout",1),(2,3,"scout",0),(3,5,"scout",1),(4,6,"runner",1)])
        self.start="2025-01-01";self.end="2025-01-08"
    def tearDown(self): self.db.close()
    def q(self,name): return run_query(self.db,name,self.start,self.end)
    def test_dau_not_sessions_and_zero_days(self):
        d={r['day']:r for r in self.q('daily')}
        self.assertEqual((d['2025-01-02']['dau'],d['2025-01-02']['sessions']),(2,3))
        self.assertEqual(d['2025-01-03']['dau'],0)
        self.assertIsNone(d['2025-01-03']['avg_session_minutes'])
        self.assertEqual(len(d),8)
    def test_retention_dedup_and_censoring(self):
        r={x['lag']:x for x in self.q('retention')}
        self.assertEqual((r[1]['eligible_players'],r[1]['returning_players'],r[1]['retention_pct']),(4,2,50.0))
        self.assertEqual((r[7]['eligible_players'],r[7]['returning_players'],r[7]['retention_pct']),(2,1,50.0))
    def test_cohort_aggregate_matches_total(self):
        r=self.q('retention'); c=self.q('cohorts')
        for row in r:
            for k in ('eligible_players','returning_players'):
                self.assertEqual(sum(x[k] for x in c if x['lag']==row['lag']),row[k])
    def test_day_zero_ordered_funnel(self):
        self.assertEqual([r['players'] for r in self.q('funnel')],[5,4,3,2,1])
    def test_role_outcomes(self):
        r={x['role']:x for x in self.q('balance')}
        self.assertEqual((r['scout']['finished_raids'],r['scout']['successful_extractions'],r['scout']['unique_players']),(3,2,1))
        self.assertAlmostEqual(r['scout']['extraction_rate_pct'],66.67)
        self.assertEqual(r['runner']['extraction_rate_pct'],100.0)
    def test_invalid_dates(self):
        with self.assertRaises(ValueError): analyze(self.db,"2024-01-01",self.end)
        with self.assertRaises(ValueError): analyze(self.db,self.end,self.start)


class GeneratorTests(unittest.TestCase):
    def test_seed_reproducible(self):
        a,b=(sqlite3.connect(":memory:") for _ in range(2)); a.row_factory=b.row_factory=sqlite3.Row
        for db in (a,b): generate(db,seed=19,start=date(2025,1,1),days=10,users_per_day=4)
        for table in ('players','sessions','events','raids','dataset_meta'):
            self.assertEqual([tuple(r) for r in a.execute(f'SELECT * FROM {table}')],[tuple(r) for r in b.execute(f'SELECT * FROM {table}')])
        self.assertEqual(analyze(a,'2025-01-01','2025-01-10'),analyze(b,'2025-01-01','2025-01-10'))
        self.assertEqual(a.execute("SELECT COUNT(*) FROM sessions WHERE session_date > '2025-01-10'").fetchone()[0],0)
        self.assertFalse(a.execute("PRAGMA foreign_key_check").fetchall())
        a.close();b.close()
    def test_export_dashboard(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=connect(Path(tmp)/'db');generate(db,seed=1,start=date(2025,1,1),days=8,users_per_day=3)
            out=Path(tmp)/'report'; export(analyze(db,'2025-01-01','2025-01-08'),out)
            self.assertIn('SYNTHETIC DEMO DATA',(out/'dashboard.html').read_text(encoding='utf-8'))
            self.assertTrue((out/'metrics.json').exists());self.assertTrue((out/'retention.csv').exists());db.close()

if __name__=='__main__': unittest.main()
