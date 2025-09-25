# scripts/ingest_understat_async.py
"""
Fetch Understat league tables (xG/xGA/xPTS) and upsert into DB.

Usage:
    python .\scripts\ingest_understat_async.py

Notes:
- Uses async Understat client; requires network access.
- Upserts by league + season + normalized team name.
- Writes progress to event_logs table in DB.
"""
import asyncio
import aiohttp
import json
from pathlib import Path
from datetime import datetime
import dateutil.parser as dp

# Ensure project root importability
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from understat import Understat
from app import create_app, db
from app.models import UnderstatTeam, EventLog
from app.utils.team_mapping import normalize_team_name_alias as normalize_team

# Configure leagues and season (adjust SEASON if you want a different year)
LEAGUE_MAP = {
    "EPL": "EPL",        # Understat key for Premier League
    "La_liga": "La_liga",# Understat key for La Liga
    "Bundesliga": "Bundesliga",
    "Serie_A": "Serie_A",
    "Ligue_1": "Ligue_1",
}
SEASON = str(datetime.utcnow().year)  # e.g., "2025"
TIMEOUT = 30

async def fetch_league(session, key):
    client = Understat(session)
    try:
        rows = await client.get_league_table(key, SEASON)
        return key, rows
    except Exception as e:
        return key, None

async def gather_all():
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as session:
        tasks = [fetch_league(session, k) for k in LEAGUE_MAP.keys()]
        results = await asyncio.gather(*tasks)
        return results

def upsert_understat_rows(session, league_key, rows):
    """
    rows: raw list-of-lists returned by Understat client, first row header
    """
    if not rows:
        return 0, 0
    header = rows[0]
    count_insert = 0
    count_upd = 0
    for r in rows[1:]:
        rec = {header[i]: r[i] for i in range(len(header))}
        raw_team = rec.get("Team") or rec.get("team") or ""
        team_norm = normalize_team(raw_team)
        # numeric casting helper
        def f(k):
            v = rec.get(k)
            try:
                return float(v) if v not in (None, "") else None
            except Exception:
                try:
                    return int(v)
                except Exception:
                    return None
        m = f("M"); w = f("W"); d = f("D"); l = f("L")
        g = f("G"); ga = f("GA"); pts = f("PTS")
        xg = f("xG"); xga = f("xGA"); xpts = f("xPTS")
        # upsert
        obj = session.query(UnderstatTeam).filter_by(league=league_key, season=SEASON, team=team_norm).first()
        if obj:
            obj.m = m; obj.w = w; obj.d = d; obj.l = l
            obj.g = g; obj.ga = ga; obj.pts = pts
            obj.xg = xg; obj.xga = xga; obj.xpts = xpts
            session.add(obj)
            count_upd += 1
        else:
            obj = UnderstatTeam(
                league=league_key,
                season=SEASON,
                team=team_norm,
                m=m, w=w, d=d, l=l,
                g=g, ga=ga, pts=pts,
                xg=xg, xga=xga, xpts=xpts
            )
            session.add(obj)
            count_insert += 1
    session.commit()
    return count_insert, count_upd

def main():
    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        loop = asyncio.get_event_loop()
        results = loop.run_until_complete(gather_all())
        sess = db.session
        total_ins = 0; total_upd = 0
        for league_key, rows in results:
            if rows is None:
                msg = f"Understat fetch failed for {league_key}"
                print(msg)
                sess.add(EventLog(level="ERROR", message=msg, meta="understat fetch returned None"))
                sess.commit()
                continue
            ins, upd = upsert_understat_rows(sess, league_key, rows)
            total_ins += ins; total_upd += upd
            print(f"{league_key}: inserted={ins} updated={upd}")
            sess.add(EventLog(level="INFO", message=f"understat: {league_key}", meta=json.dumps({"inserted":ins,"updated":upd})))
            sess.commit()
        print(f"Done. total_inserted={total_ins} total_updated={total_upd}")
    finally:
        ctx.pop()

if __name__ == "__main__":
    main()
