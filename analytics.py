#!/usr/bin/env python3
"""Relay | Analyze event CSVs or simulate an extraction game, entirely offline."""
from __future__ import annotations

import argparse
from contextlib import closing
import csv
from datetime import date, timedelta
from html import escape
import json
import math
from pathlib import Path
import random
import sqlite3
from statistics import mean

ROOT = Path(__file__).resolve().parent
SQL = ROOT
QUERIES = ("daily", "retention", "cohorts", "funnel", "balance", "platform_retention")


def parse_day(value: str) -> date:
    return date.fromisoformat(value)


def connect(path: Path) -> sqlite3.Connection:
    db = sqlite3.connect(path)
    db.execute("PRAGMA foreign_keys = ON")
    db.row_factory = sqlite3.Row
    return db


def create_schema(db: sqlite3.Connection) -> None:
    db.executescript((SQL / "schema.sql").read_text(encoding="utf-8"))


def generate(db: sqlite3.Connection, *, seed: int, start: date, days: int, users_per_day: int) -> None:
    """Generate a deterministic, non-production dataset, sampled only within the observation horizon."""
    if not 8 <= days <= 365 or not 1 <= users_per_day <= 2000:
        raise ValueError("days must be 8–365 and users-per-day 1–2000")
    create_schema(db)
    rng = random.Random(seed)
    end = start + timedelta(days=days - 1)
    db.executemany("INSERT INTO dataset_meta VALUES (?,?)", [
        ("seed", str(seed)), ("start_date", start.isoformat()), ("end_date", end.isoformat()),
        ("source", "synthetic_demo_only"), ("users_per_day", str(users_per_day)),
    ])
    pid = sid = eid = rid = 0
    platforms = ("pc", "console")
    roles = ("scout", "guardian", "runner")
    def event(session_id: int, minute: int, kind: str) -> None:
        nonlocal eid
        eid += 1
        db.execute("INSERT INTO events VALUES (?,?,?,?)", (eid, session_id, minute, kind))

    with db:
        for i in range(days):
            signup = start + timedelta(days=i)
            for _ in range(users_per_day + rng.randint(0, max(1,users_per_day//4))):
                pid += 1
                platform = rng.choices(platforms, weights=(67,33))[0]
                region = rng.choice(("asia", "europe", "americas"))
                db.execute("INSERT INTO players VALUES (?,?,?,?)", (pid, signup.isoformat(), platform, region))
                will_play = rng.random() < .94
                tutorial_started = will_play and rng.random() < .88
                tutorial_complete = tutorial_started and rng.random() < (.76 if platform == "pc" else .69)
                day0_raid = tutorial_complete and rng.random() < .87
                affinity = rng.betavariate(2.0, 4.0)
                for offset in range(days-i):
                    # Day 1 and 7 are explicit simulated return opportunities; no user activity beyond horizon.
                    p = min(.80, (0.50 + .55 * affinity + .14*tutorial_complete) * math.exp(-offset/6.5) / math.sqrt(offset+1))
                    if offset == 0:
                        active = will_play
                    else:
                        active = rng.random() < p
                    if not active:
                        continue
                    session_count = 1 + int(rng.random() < .23) + int(rng.random() < .05)
                    for j in range(session_count):
                        sid += 1
                        minutes = rng.randint(5,55)
                        session_date = (signup+timedelta(days=offset)).isoformat()
                        db.execute("INSERT INTO sessions VALUES (?,?,?,?)", (sid,pid,session_date,minutes))
                        if offset==0 and j==0:
                            if tutorial_started:
                                event(sid,0,"tutorial_start")
                            if tutorial_complete:
                                event(sid,2,"tutorial_complete")
                            if day0_raid:
                                event(sid,3,"raid_enter")
                                rid += 1
                                role = rng.choice(roles)
                                extraction_prob = {"scout":.56,"guardian":.50,"runner":.60}[role]
                                db.execute("INSERT INTO raids VALUES (?,?,?,?)", (rid,sid,role,int(rng.random()<extraction_prob)))
                                event(sid,4,"raid_finish")
                        elif offset > 0 or (j>0 and day0_raid):
                            # Each simulated raid finishes with a binary outcome; unrecorded attempts are not included.
                            for _ in range(rng.randint(1,2)):
                                role=rng.choice(roles)
                                probability={"scout":.56,"guardian":.50,"runner":.60}[role]
                                rid += 1
                                db.execute("INSERT INTO raids VALUES (?,?,?,?)", (rid,sid,role,int(rng.random()<probability)))
    db.commit()


def get_metadata(db: sqlite3.Connection) -> dict[str, str]:
    return dict(db.execute("SELECT key,value FROM dataset_meta"))


def run_query(db: sqlite3.Connection, name: str, start: str, end: str) -> list[dict]:
    if name not in QUERIES:
        raise ValueError(f"Unknown query: {name}")
    return [dict(r) for r in db.execute((SQL/f"{name}.sql").read_text(encoding="utf-8"),
                                             {"start_date":start,"end_date":end})]


def analyze(db: sqlite3.Connection, start: str, end: str) -> dict:
    meta=get_metadata(db)
    lo,hi=parse_day(start),parse_day(end)
    if lo>hi or lo<parse_day(meta["start_date"]) or hi>parse_day(meta["end_date"]):
        raise ValueError("Report range must lie within dataset observation horizon and start <= end")
    return {"data_source":meta["source"],"seed":int(meta["seed"]),"start_date":start,"end_date":end,
            **{q: run_query(db,q,start,end) for q in QUERIES}}


def as_num(value):
    if value is None:
        return "—"
    if isinstance(value,int):
        return f"{value:,}"
    return escape(str(value))


def table(rows: list[dict], labels: dict[str,str]|None=None) -> str:
    if not rows:
        return "<p class='note'>No eligible observations in window.</p>"
    names=list(rows[0]); labels=labels or {}
    head="".join(f"<th scope='col'>{escape(labels.get(k,k.replace('_',' ')))}</th>" for k in names)
    data="".join("<tr>"+"".join(f"<td>{as_num(r[k]) if not isinstance(r[k],str) else escape(r[k])}</td>" for k in names)+"</tr>" for r in rows)
    return f"<div class='table-wrap'><table><thead><tr>{head}</tr></thead><tbody>{data}</tbody></table></div>"


def trend_svg(rows: list[dict]) -> str:
    W,H=850,260; x0,x1=62,816; y0,y1=220,20
    top=max((r["sessions"] for r in rows),default=1) or 1
    top=math.ceil(top/100)*100
    def x(i): return x0+(x1-x0)*i/max(1,len(rows)-1)
    def y(v): return y0-(y0-y1)*v/top
    grid="".join(f'<line x1="{x0}" y1="{y(top*j/4):.1f}" x2="{x1}" y2="{y(top*j/4):.1f}" stroke="#293e55"/><text x="{x0-9}" y="{y(top*j/4)+4:.1f}" text-anchor="end">{round(top*j/4):,}</text>' for j in range(5))
    ticks="".join(f'<text x="{x(i):.1f}" y="244" text-anchor="middle">{r["day"][5:]}</text>' for i,r in enumerate(rows) if i in {0,(len(rows)-1)//4,(len(rows)-1)//2,3*(len(rows)-1)//4,len(rows)-1})
    lines=""
    for k,c in (("sessions","#80c7ff"),("dau","#5eead4")):
        points=" ".join(f"{x(i):.1f},{y(r[k]):.1f}" for i,r in enumerate(rows))
        lines+=f'<polyline points="{points}" fill="none" stroke="{c}" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>'
        if len(rows)==1: lines+=f'<circle cx="{x(0)}" cy="{y(rows[0][k])}" r="5" fill="{c}"/>'
    return f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="Daily active users and sessions"><g fill="#c8d8e8" font-size="12">{grid}{ticks}</g>{lines}</svg><div class="legend"><span class="teal">●</span> DAU &nbsp; <span class="blue">●</span> Sessions</div>'


def bars(rows, label, value, count, percent=True):
    vals=[]
    for r in rows:
        v=r[value] or 0; width=min(100,max(0,v)); suffix="%" if percent else ""
        vals.append(f'<div class="bar-row"><div><span>{escape(str(r[label]))}</span><strong>{v:.2f}{suffix}</strong></div><div class="track"><div style="width:{width:.2f}%"></div></div><small>{escape(count(r))}</small></div>')
    return "".join(vals) or "<p class='note'>No eligible observations.</p>"


def make_html(data: dict) -> str:
    ret={r["lag"]:r for r in data["retention"]}; daily=data["daily"]
    def card(label,val,note): return f'<div class="kpi"><span>{label}</span><strong>{val}</strong><small>{note}</small></div>'
    def ret_card(l):
        r=ret.get(l)
        return card(f"D{l} RETENTION",f"{r['retention_pct']:.2f}%" if r else "—",f"{r['returning_players']:,} / {r['eligible_players']:,} eligible players" if r else "No eligible players")
    total_sessions=sum(r['sessions'] for r in daily)
    avg_dau=mean(r['dau'] for r in daily) if daily else 0
    cards=card("AVG DAILY ACTIVE",f"{avg_dau:,.0f}", f"{len(daily)} complete calendar days")+card("TOTAL SESSIONS",f"{total_sessions:,}","Includes repeat sessions")+ret_card(1)+ret_card(7)
    funnel=bars(data['funnel'],'stage','signup_conversion_pct',lambda r:f"{r['players']:,} unique players")
    balance=bars(data['balance'],'role','extraction_rate_pct',lambda r:f"{r['successful_extractions']:,} / {r['finished_raids']:,} finished raids")
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Relay | Game telemetry analytics</title>
<style>
:root{{--bg:#0c1420;--panel:#152334;--ink:#eef6ff;--muted:#a2b5c9;--teal:#5eead4;--blue:#80c7ff;--line:#293e55}}*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 system-ui,-apple-system,BlinkMacSystemFont,Segoe UI,sans-serif}}main{{max-width:1100px;margin:auto;padding:40px 22px 65px}}header{{border-bottom:1px solid var(--line);padding-bottom:18px;margin-bottom:20px}}h1{{font-size:clamp(28px,5vw,48px);line-height:1.1;margin:4px 0 10px;letter-spacing:-.035em}}h2{{font-size:19px;margin:0 0 8px}}p{{margin:4px 0 12px;color:var(--muted)}}.eyebrow{{font-size:12px;text-transform:uppercase;letter-spacing:.14em;color:var(--teal);font-weight:700}}.badge{{display:inline-block;color:#fcd34d;background:#3e3320;border:1px solid #675025;padding:5px 10px;border-radius:6px;font-size:12px;font-weight:700}}.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:12px;margin-bottom:18px}}.kpi,.panel{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:20px}}.kpi span,.kpi small{{display:block;color:var(--muted);font-size:12px}}.kpi strong{{font-size:28px;display:block;line-height:1.45;color:var(--teal)}}.panel{{margin-bottom:16px}}.grid{{display:grid;grid-template-columns:1fr 1fr;gap:16px}}.legend,.note,small{{color:var(--muted);font-size:12px}}.teal{{color:var(--teal)}}.blue{{color:var(--blue)}}svg{{display:block;width:100%;max-height:350px}}.bar-row{{margin:15px 0}}.bar-row>div:first-child{{display:flex;justify-content:space-between;gap:12px}}.bar-row strong{{color:var(--teal)}}.track{{height:10px;background:#26394c;border-radius:12px;overflow:hidden;margin:5px 0}}.track div{{height:100%;background:linear-gradient(90deg,#1e7d90,#5eead4)}}.table-wrap{{overflow:auto}}table{{border-collapse:collapse;width:100%;white-space:nowrap;font-size:13px}}td,th{{text-align:left;padding:9px 12px;border-bottom:1px solid var(--line)}}th{{color:var(--muted);font-weight:500;text-transform:uppercase;font-size:11px;letter-spacing:.05em}}tbody tr:last-child td{{border:0}}footer{{font-size:12px;color:var(--muted);border-top:1px solid var(--line);padding-top:18px}}summary{{cursor:pointer;color:var(--teal)}}@media(max-width:850px){{.kpis{{grid-template-columns:repeat(2,1fr)}}.grid{{grid-template-columns:1fr}}}}@media(max-width:460px){{main{{padding:24px 12px}}.kpis{{grid-template-columns:1fr}}.panel{{padding:15px}}}}
</style></head><body><main><header><div class="eyebrow">Relay extraction arena / Portfolio analytics</div><h1>Game telemetry pulse</h1><div class="badge">SYNTHETIC DEMO DATA</div><p>Observation window: {escape(data['start_date'])} → {escape(data['end_date'])} · seed {data['seed']} · UTC calendar dates</p></header>
<div class="kpis">{cards}</div>
<section class="panel"><h2>Daily activity</h2><p>Distinct active players versus total recorded sessions.</p>{trend_svg(daily)}</section>
<div class="grid"><section class="panel"><h2>New-player day-0 funnel</h2><p>Signup conversion; subsequent tutorial stages require a valid event sequence in one session.</p>{funnel}</section><section class="panel"><h2>Extraction by role</h2><p>Descriptive rate among finished raids only. Role selection and player skill are confounders, not evidence of causal balance.</p>{balance}</section></div>
<section class="panel"><h2>Weekly signup cohorts</h2><p>D1 and D7 exact-day retention. Each row excludes signups without enough follow-up time.</p>{table(data['cohorts'])}</section>
<section class="panel"><h2>D7 retention by platform</h2><p>Use eligible and returned counts to understand sample size; do not infer causal platform effects.</p>{table(data['platform_retention'])}</section>
<section class="panel"><h2>Daily activity table</h2><details><summary>Show full date-level metrics</summary>{table(daily)}</details></section>
<footer>AI-assisted personal learning project · Python + SQLite · no real game, user, or commercial data. This dashboard demonstrates metric definitions and reproducible analytics, not a business performance claim.</footer></main></body></html>'''


def export(data: dict, out: Path) -> None:
    out.mkdir(parents=True,exist_ok=True)
    (out/"metrics.json").write_text(json.dumps(data,indent=2,ensure_ascii=False)+"\n",encoding="utf-8")
    for q in QUERIES:
        rows=data[q]
        path=out/f"{q}.csv"
        with path.open("w",newline="",encoding="utf-8") as f:
            if rows:
                writer=csv.DictWriter(f,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    (out/"dashboard.html").write_text(make_html(data),encoding="utf-8")


def main() -> None:
    from scripts import relay
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="operation",required=True)
    relay.add_commands(sub)
    def generation_args(p):
        p.add_argument("--seed",type=int,default=42); p.add_argument("--start",default="2025-09-01",type=parse_day)
        p.add_argument("--days",type=int,default=42); p.add_argument("--users-per-day",type=int,default=70)
    gen=sub.add_parser("generate",help="create a new SQLite DB"); generation_args(gen); gen.add_argument("--db",type=Path,default=Path("build/game.db")); gen.add_argument("--replace",action="store_true")
    rep=sub.add_parser("report",help="analyze existing demo DB"); rep.add_argument("--db",type=Path,default=Path("build/game.db")); rep.add_argument("--start"); rep.add_argument("--end"); rep.add_argument("--out",type=Path,default=Path("build/report"))
    both=sub.add_parser("all",help="generate+report in a single command"); generation_args(both); both.add_argument("--out",type=Path,default=Path("build")); both.add_argument("--replace",action="store_true")
    args=parser.parse_args()
    if args.operation in ("demo", "events", "inspect"):
        try:
            relay.run(args, generate)
        except (ValueError, OSError, sqlite3.Error, csv.Error, OverflowError) as error:
            parser.error(str(error))
        return
    if args.operation in ("generate","all"):
        path=args.db if args.operation=="generate" else args.out/"game.db"
        if not 8 <= args.days <= 365 or not 1 <= args.users_per_day <= 2000:
            parser.error("days must be 8–365 and users-per-day 1–2000")
        if path.exists():
            if not args.replace: parser.error(f"{path} exists; choose another output or use --replace")
            path.unlink()
        path.parent.mkdir(parents=True,exist_ok=True)
        with closing(connect(path)) as db:
            generate(db,seed=args.seed,start=args.start,days=args.days,users_per_day=args.users_per_day)
            print(f"Generated {db.execute('SELECT COUNT(*) FROM players').fetchone()[0]:,} synthetic signup records in {path}")
            if args.operation=="all":
                m=get_metadata(db); export(analyze(db,m['start_date'],m['end_date']),args.out/"report")
                print(f"Report: {args.out/'report/dashboard.html'}")
    elif args.operation=="report":
        if not args.db.is_file(): parser.error(f"Database not found: {args.db}")
        with closing(sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory=sqlite3.Row
            m=get_metadata(db); export(analyze(db,args.start or m['start_date'],args.end or m['end_date']),args.out)
            print(f"Report: {args.out/'dashboard.html'}")

if __name__=="__main__":
    main()
