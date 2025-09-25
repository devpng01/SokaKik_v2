# scripts/assign_rounds_from_fixtures.py
"""
Sync fixtures JSON -> matches table, set round_number and scheduled_utc.

Run:
    python .\scripts\assign_rounds_from_fixtures.py

Behavior:
- Looks in ./current_season_fixtures for files like epl-2025.json, bundesliga-2025.json, etc.
- Each JSON is a list of fixtures with keys: MatchNumber, RoundNumber, DateUtc, Location, HomeTeam, AwayTeam, HomeTeamScore, AwayTeamScore
- Normalizes team names and attempts to find the DB match row using:
    1) exact match on home/away + scheduled UTC
    2) date-only match on same day
    3) fuzzy +/-12 hour window
- Updates match.round_number and scheduled_utc if found, or inserts a new match row if missing
- Logs per-file summary to event_logs
"""
import json
from pathlib import Path
from datetime import datetime, timedelta, timezone
import dateutil.parser as dp
import difflib

# ensure project root is on sys.path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import Match, EventLog
from app.utils.team_mapping import normalize_team_name_alias as normalize_team

FIXTURE_DIR = Path("current_season_fixtures")
FILE_MAP = {
    "epl-2025.json": "E0",
    "la-liga-2025.json": "SP1",
    "bundesliga-2025.json": "D1",
    "serie-a-2025.json": "I1",
    "ligue-1-2025.json": "F1",
}

TIME_TOLERANCE_HOURS = 12


def parse_iso_to_utc(dt_str):
    """
    Parse an ISO datetime string (with or without tz) and return a naive UTC datetime.
    Returns None if parsing fails or dt_str is falsy.
    """
    if not dt_str:
        return None
    try:
        dt = dp.parse(dt_str)
    except Exception:
        return None
    # If aware, convert to UTC then drop tzinfo to store naive UTC in DB
    if dt.tzinfo is not None:
        dt_utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt_utc
    # naive datetime: assume it's already UTC (CSV/JSON should be UTC).
    return dt


def find_db_match(session, league, home_n, away_n, scheduled_dt):
    # 1) exact datetime
    if scheduled_dt:
        q = session.query(Match).filter_by(
            league=league, home_team=home_n, away_team=away_n, scheduled_utc=scheduled_dt
        ).first()
        if q:
            return q
    # 2) same date match
    if scheduled_dt:
        q = session.query(Match).filter(
            Match.league == league,
            Match.home_team == home_n,
            Match.away_team == away_n,
            db.func.date(Match.scheduled_utc) == db.func.date(scheduled_dt)
        ).first()
        if q:
            return q
    # 3) fuzzy +/- TIME_TOLERANCE_HOURS
    if scheduled_dt:
        start = scheduled_dt - timedelta(hours=TIME_TOLERANCE_HOURS)
        end = scheduled_dt + timedelta(hours=TIME_TOLERANCE_HOURS)
        q = session.query(Match).filter(
            Match.league == league,
            Match.home_team == home_n,
            Match.away_team == away_n,
            Match.scheduled_utc.between(start, end)
        ).first()
        if q:
            return q
    # 4) fallback: search by date only with fuzzy name matching
    if scheduled_dt:
        candidates = session.query(Match).filter(
            Match.league == league,
            db.func.date(Match.scheduled_utc) == db.func.date(scheduled_dt)
        ).all()
        if candidates:
            home_names = {c.home_team for c in candidates}
            away_names = {c.away_team for c in candidates}
            home_best = difflib.get_close_matches(home_n, list(home_names), n=1, cutoff=0.6)
            away_best = difflib.get_close_matches(away_n, list(away_names), n=1, cutoff=0.6)
            if home_best and away_best:
                q = session.query(Match).filter(
                    Match.league == league,
                    Match.home_team == home_best[0],
                    Match.away_team == away_best[0],
                    db.func.date(Match.scheduled_utc) == db.func.date(scheduled_dt)
                ).first()
                if q:
                    return q
    return None


def process_file(session, path: Path, league_code: str):
    with open(path, "r", encoding="utf-8") as fh:
        fixtures = json.load(fh)
    # group fixtures by round number, calculate earliest & latest per round
    rounds = {}
    updates = 0
    inserts = 0
    unresolved = 0
    for fx in fixtures:
        rn = fx.get("RoundNumber")
        dt = parse_iso_to_utc(fx.get("DateUtc"))
        home_raw = fx.get("HomeTeam") or fx.get("home_team")
        away_raw = fx.get("AwayTeam") or fx.get("away_team")
        if not home_raw or not away_raw:
            unresolved += 1
            continue
        home = normalize_team(home_raw)
        away = normalize_team(away_raw)

        # collect per-round extents
        if rn is not None:
            entry = rounds.setdefault(rn, {"min": None, "max": None, "count": 0})
            if dt:
                if entry["min"] is None or dt < entry["min"]:
                    entry["min"] = dt
                if entry["max"] is None or dt > entry["max"]:
                    entry["max"] = dt
            entry["count"] += 1

        # find DB match
        match = find_db_match(session, league_code, home, away, dt)
        if match:
            # update scheduled_utc if incoming dt present and differs
            updated = False
            if dt and (match.scheduled_utc is None or abs((match.scheduled_utc - dt).total_seconds()) > 60):
                match.scheduled_utc = dt
                updated = True
            if rn is not None and (match.round_number is None or match.round_number != rn):
                match.round_number = rn
                updated = True
            # update scores if present
            if fx.get("HomeTeamScore") is not None:
                try:
                    hs = int(fx.get("HomeTeamScore"))
                    as_ = int(fx.get("AwayTeamScore"))
                    if match.home_score != hs or match.away_score != as_:
                        match.home_score = hs
                        match.away_score = as_
                        # set result field
                        if hs > as_:
                            match.result = "H"
                        elif hs < as_:
                            match.result = "A"
                        else:
                            match.result = "D"
                        updated = True
                except Exception:
                    pass
            if updated:
                session.add(match)
                session.commit()
                updates += 1
            # nothing to do if not updated
        else:
            # create minimal match row (scheduled_utc may be None)
            newm = Match(
                league = league_code,
                season = path.stem.split("-")[-1],
                round_number = rn,
                home_team = home,
                away_team = away,
                scheduled_utc = dt,
                source = f"fixtures_json:{path.name}"
            )
            session.add(newm)
            session.commit()
            inserts += 1

    # log round summaries
    for rn, info in rounds.items():
        msg = f"Round {rn} for {league_code}: fixtures={info['count']} start={info['min']} end={info['max']}"
        el = EventLog(level="INFO", message=msg, meta=f"file={path.name}")
        session.add(el)
    session.commit()
    summary = {"file": path.name, "league": league_code, "updates": updates, "inserts": inserts, "unresolved": unresolved, "rounds": len(rounds)}
    return summary


def main():
    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        sess = db.session
        summaries = []
        for fname, code in FILE_MAP.items():
            path = FIXTURE_DIR.joinpath(fname)
            if not path.exists():
                print(f"Skipping missing fixture file: {path}")
                continue
            print(f"Processing fixture file: {path.name}")
            s = process_file(sess, path, code)
            summaries.append(s)
            print(f"  processed: updates={s['updates']} inserts={s['inserts']} unresolved={s['unresolved']} rounds={s['rounds']}")
        # write a top-level event log
        el = EventLog(level="INFO", message="Assigned rounds from fixtures", meta=str(summaries)[:2000])
        sess.add(el)
        sess.commit()
        print("Done.")
    finally:
        ctx.pop()


if __name__ == "__main__":
    main()
