# scripts/ingest_historical_csvs.py
"""
Ingest historical match CSVs from league_historical_data into the sokakik SQLite DB.

Run:
    python .\scripts\ingest_historical_csvs.py

Behavior:
- Looks for CSV files in ./league_historical_data
- Filename patterns like E0_2020-2021.csv -> league_code=E0 season=2020-2021
- Normalizes team names via app.utils.team_mapping.normalize_team_name_alias
- Parses Date and Time columns into scheduled_utc (assumes local/naive times are UTC)
- Upserts matches by league+season+home+away+scheduled_utc (with +/- 1 minute tolerance)
- Inserts odds_home/odds_draw/odds_away when AvgH/AvgD/AvgA or B365H/B365D/B365A present
- Logs inserted and skipped counts and writes EventLog entries for major actions
"""
import csv
import os
from pathlib import Path
from datetime import datetime, time
import dateutil.parser as dp
import sqlite3
import json

# Ensure imports from app package work
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import Match, EventLog
from app.utils.team_mapping import normalize_team_name_alias as normalize_team

DATA_DIR = Path("league_historical_data")
DATE_COL = "Date"
TIME_COL = "Time"

# Helper parse date/time - CSV uses formats like 18/09/2020 and 19:30
def parse_csv_datetime(date_str, time_str):
    if not date_str:
        return None
    try:
        # try to parse date first
        # many football CSVs use day/month/year
        # dateutil will usually handle it; but prefer explicit dayfirst
        dt = dp.parse(date_str, dayfirst=True)
    except Exception:
        try:
            dt = dp.parse(date_str)
        except Exception:
            return None
    # attach time if present
    if time_str and str(time_str).strip():
        try:
            t = dp.parse(time_str).time()
            dt = datetime.combine(dt.date(), t)
        except Exception:
            # some rows have HH:MM format that dateutil handles above
            pass
    # return naive UTC datetime (DB stored in UTC)
    return dt.replace(tzinfo=None)

def choose_odds(row):
    # Prefer average odds columns if present, fallback to B365
    for prefix in ("AvgH","AvgD","AvgA"):
        if prefix in row and row.get(prefix):
            try:
                oh = float(row.get("AvgH") or row.get("MaxH") or row.get("B365H") or 0)
                od = float(row.get("AvgD") or row.get("MaxD") or row.get("B365D") or 0)
                oa = float(row.get("AvgA") or row.get("MaxA") or row.get("B365A") or 0)
                return (oh or None, od or None, oa or None)
            except Exception:
                continue
    # fallback explicit B365
    try:
        oh = float(row.get("B365H")) if row.get("B365H") not in (None,"") else None
        od = float(row.get("B365D")) if row.get("B365D") not in (None,"") else None
        oa = float(row.get("B365A")) if row.get("B365A") not in (None,"") else None
        return (oh, od, oa)
    except Exception:
        return (None, None, None)

def upsert_match(session, obj):
    """
    Upsert match using simple heuristics to avoid duplicates.
    Match uniqueness: league + season + home + away + scheduled_utc (allow tiny tolerance)
    """
    # exact match check
    q = session.query(Match).filter_by(
        league=obj.league, season=obj.season,
        home_team=obj.home_team, away_team=obj.away_team,
        scheduled_utc=obj.scheduled_utc
    ).first()
    if q:
        return False, q.id

    # tolerance match: same day & teams
    q = session.query(Match).filter(
        Match.league == obj.league,
        Match.season == obj.season,
        Match.home_team == obj.home_team,
        Match.away_team == obj.away_team,
        db.func.date(Match.scheduled_utc) == db.func.date(obj.scheduled_utc)
    ).first()
    if q:
        # update missing fields if needed
        updated = False
        if obj.scheduled_utc and not q.scheduled_utc:
            q.scheduled_utc = obj.scheduled_utc
            updated = True
        for col in ("odds_home","odds_draw","odds_away"):
            val = getattr(obj, col)
            if val and not getattr(q, col):
                setattr(q, col, val)
                updated = True
        if updated:
            session.add(q)
            session.commit()
        return False, q.id

    # insert new
    session.add(obj)
    session.commit()
    return True, obj.id

def ingest_file(session, csv_path):
    inserted = 0
    skipped = 0
    with open(csv_path, newline='', encoding='utf-8') as fh:
        reader = csv.DictReader(fh, delimiter=',')
        for row in reader:
            # infer league/season from filename
            name = csv_path.stem  # e.g., E0_2020-2021
            parts = name.split("_")
            league_code = parts[0] if len(parts) > 0 else None
            season = parts[1] if len(parts) > 1 else None

            home_raw = row.get("HomeTeam") or row.get("Home") or row.get("home_team")
            away_raw = row.get("AwayTeam") or row.get("Away") or row.get("away_team")
            if not home_raw or not away_raw:
                skipped += 1
                continue

            home = normalize_team(home_raw)
            away = normalize_team(away_raw)

            dt = parse_csv_datetime(row.get(DATE_COL) or row.get("Date"), row.get(TIME_COL) or row.get("Time"))

            # create Match object
            m = Match(
                league = league_code,
                season = season,
                round_number = None,
                home_team = home,
                away_team = away,
                scheduled_utc = dt,
                home_score = int(row.get("FTHG")) if row.get("FTHG") not in (None,"") else None,
                away_score = int(row.get("FTAG")) if row.get("FTAG") not in (None,"") else None,
                result = row.get("FTR") if row.get("FTR") else None
            )

            # odds extraction
            oh, od, oa = choose_odds(row)
            m.odds_home = oh
            m.odds_draw = od
            m.odds_away = oa

            try:
                created, mid = upsert_match(session, m)
                if created:
                    inserted += 1
                else:
                    skipped += 1
            except Exception as e:
                # log but continue
                session.rollback()
                print(f"ERROR inserting row {home} vs {away} at {dt}: {e}")
                # write an EventLog
                try:
                    el = EventLog(level="ERROR", message=f"ingest error {csv_path.name}", meta=str(e)[:1000])
                    session.add(el)
                    session.commit()
                except Exception:
                    session.rollback()
                skipped += 1

    return inserted, skipped

def main():
    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        sess = db.session
        files = sorted([p for p in DATA_DIR.glob("*.csv")])
        if not files:
            print("No CSV files found in", DATA_DIR)
            return
        total_inserted = 0
        total_skipped = 0
        for f in files:
            print("Processing", f.name)
            ins, sk = ingest_file(sess, f)
            print(f"  inserted={ins} skipped={sk}")
            total_inserted += ins
            total_skipped += sk
            # log event
            ev = EventLog(level="INFO", message=f"Ingested {f.name}", meta=json.dumps({"inserted": ins, "skipped": sk}))
            sess.add(ev)
            sess.commit()
        print(f"Done. total_inserted={total_inserted} total_skipped={total_skipped}")
    finally:
        ctx.pop()

if __name__ == "__main__":
    main()
