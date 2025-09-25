# scripts/ingest_understat.py
import asyncio
import aiohttp
import pandas as pd
from understat import Understat
from app import create_app, db
from app.models import UnderstatTeam

LEAGUE_KEYS = ["EPL","La_liga","Bundesliga","Serie_A","Ligue_1"]
SEASON = "2025"

async def fetch(session, key):
    client = Understat(session)
    rows = await client.get_league_table(key, SEASON)
    return key, rows

async def main_async():
    async with aiohttp.ClientSession() as session:
        tasks = [fetch(session, lk) for lk in LEAGUE_KEYS]
        return await asyncio.gather(*tasks)

def main():
    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        results = asyncio.run(main_async())
        records = []
        for league_key, rows in results:
            if not rows:
                continue
            header = rows[0]
            for row in rows[1:]:
                rec = {header[i]: row[i] for i in range(len(header))}
                rec["league"] = league_key
                records.append(rec)
        df = pd.DataFrame(records)
        # write to DB (upsert)
        for _, r in df.iterrows():
            obj = UnderstatTeam.query.filter_by(league=r['league'], team=r['Team'], season=SEASON).first()
            if not obj:
                obj = UnderstatTeam(league=r['league'], season=SEASON, team=r['Team'])
            obj.xg = float(r.get('xG') or 0)
            obj.xga = float(r.get('xGA') or 0)
            obj.xpts = float(r.get('xPTS') or 0)
            db.session.add(obj)
        db.session.commit()
    finally:
        ctx.pop()
