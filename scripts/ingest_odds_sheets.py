# scripts/ingest_odds_sheets.py
"""
Ingest 1X2 odds from Google Sheets (league_odds) into matches table.

Run:
    python .\scripts\ingest_odds_sheets.py

Requirements:
- SERVICE_ACCOUNT_JSON file at project root: sokakikodds-c480360f8110.json
- Google Sheet named "league_odds" with tabs named:
    epl_odds, laliga_odds, ligue1_odds, seriea_odds, bundesliga_odds
- Each row should contain at least: event_name or home/away, commence/commence_date/date, odd_1/odd_draw/odd_2, bookmaker
"""
import sys
from pathlib import Path
from datetime import timezone, timedelta
import logging
import difflib
import json

# NEW IMPORTS
from sqlalchemy import text
import pytz

# ensure project root importability
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import gspread
from oauth2client.service_account import ServiceAccountCredentials
import dateutil.parser as dp

from app import create_app, db
from app.models import Match, EventLog
from app.utils.team_mapping import normalize_team_name_alias as normalize_team

# CONFIG
SERVICE_ACCOUNT_JSON = "sokakikodds-c480360f8110.json"
SPREADSHEET_NAME = "league_odds"
BOOKMAKER_PREFERENCE = ["Betfair", "Unibet", "Ladbrokes", "SportsBet"]


# helpers
def parse_date_to_utc(dt_str):
    """
    Parse a date/time from the sheet and return a naive UTC datetime when possible.
    If the value is date-only (no time component) return a datetime at midnight UTC
    but mark it as date-only by returning (dt_naive_utc, True).
    Otherwise return (dt_naive_utc, False).
    """
    if not dt_str:
        return None, False
    try:
        dt = dp.parse(str(dt_str), dayfirst=False, fuzzy=True)
    except Exception:
        return None, False

    has_time = not (dt.hour == 0 and dt.minute == 0 and dt.second == 0 and ('00:00' not in str(dt_str)))
    # If parsed value is naive
    if dt.tzinfo is None:
        # assume the sheet uses UTC or date-only; we keep naive UTC for DB
        return dt.replace(tzinfo=None), not has_time
    # convert aware -> UTC naive
    dt_utc = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt_utc, not has_time


def float_or_none(s):
    try:
        if s is None or s == "":
            return None
        return float(s)
    except Exception:
        return None


def best_odds_aggregate(rows):
    best = {"h": (None, None), "d": (None, None), "a": (None, None)}  # value, bookmaker
    pref_index = {b.lower(): i for i, b in enumerate(BOOKMAKER_PREFERENCE)}
    for r in rows:
        b = (r.get("bookmaker") or "").strip()
        bkey = b.lower()
        # support different column names
        h = float_or_none(r.get("odd_1") or r.get("odd_h") or r.get("home") or r.get("odd_home"))
        a = float_or_none(r.get("odd_2") or r.get("odd_a") or r.get("away") or r.get("odd_away"))
        d = float_or_none(r.get("odd_draw") or r.get("odd_x") or r.get("draw"))
        for key, val in (("h", h), ("d", d), ("a", a)):
            if val is None:
                continue
            cur_val, cur_b = best[key]
            if cur_val is None or val > cur_val:
                best[key] = (val, b)
            elif val == cur_val and cur_b is not None:
                cur_i = pref_index.get((cur_b or "").lower(), 999)
                new_i = pref_index.get(bkey, 999)
                if new_i < cur_i:
                    best[key] = (val, b)
    return best["h"][0], best["d"][0], best["a"][0]


def _simple_alias_norm(name: str) -> str:
    # extra cleanup for odds feed variants
    if not name:
        return ""
    s = name.lower().replace(".", " ").replace("1 fc", "1 fc ").replace("fc ", " ").replace("ac ", "ac ").strip()
    s = s.replace("  ", " ")
    # title-case fallback
    return " ".join([p.capitalize() if len(p) > 1 else p.upper() for p in s.split()])


def find_match_id(session, home_n, away_n, scheduled_dt):
    """
    Improved match-finding:
    - scheduled_dt may be date-only; prefer date-only matching in that case
    - attempt exact, date-only exact, date-only fuzzy, +/-24h window, last resort global fuzzy
    """
    # normalize names via canonical mapping then alias cleanup
    home_n = normalize_team(home_n) if home_n else ""
    away_n = normalize_team(away_n) if away_n else ""
    home_alias = _simple_alias_norm(home_n)
    away_alias = _simple_alias_norm(away_n)

    # helper to fetch as text
    def _fetch_one(sql, params):
        row = session.execute(text(sql), params).fetchone()
        return row[0] if row else None

    # 1) exact datetime + names
    if scheduled_dt is not None:
        id_ = _fetch_one(
            "SELECT id FROM matches WHERE home_team=:home AND away_team=:away AND scheduled_utc=:scheduled LIMIT 1",
            {"home": home_n, "away": away_n, "scheduled": scheduled_dt}
        )
        if id_:
            return id_

    # 2) date-only exact names
    if scheduled_dt is not None:
        id_ = _fetch_one(
            "SELECT id FROM matches WHERE home_team=:home AND away_team=:away AND date(scheduled_utc)=date(:scheduled) LIMIT 1",
            {"home": home_n, "away": away_n, "scheduled": scheduled_dt}
        )
        if id_:
            return id_

    # 3) date-only fuzzy names
    if scheduled_dt is not None:
        cand_rows = session.execute(
            text("SELECT id, home_team, away_team, scheduled_utc FROM matches WHERE date(scheduled_utc)=date(:scheduled)"),
            {"scheduled": scheduled_dt}
        ).fetchall()
        if cand_rows:
            home_names = [r[1] for r in cand_rows]
            away_names = [r[2] for r in cand_rows]
            # try normalized alias direct match first
            for r in cand_rows:
                if _simple_alias_norm(r[1]) == home_alias and _simple_alias_norm(r[2]) == away_alias:
                    return r[0]
            # fuzzy fallback
            home_best = difflib.get_close_matches(home_n, home_names, n=1, cutoff=0.55)
            away_best = difflib.get_close_matches(away_n, away_names, n=1, cutoff=0.55)
            if home_best and away_best:
                row = session.execute(
                    text("SELECT id FROM matches WHERE home_team=:home AND away_team=:away AND date(scheduled_utc)=date(:scheduled) LIMIT 1"),
                    {"home": home_best[0], "away": away_best[0], "scheduled": scheduled_dt}
                ).fetchone()
                if row:
                    return row[0]

    # 4) +/-24 hours (wider tolerance)
    if scheduled_dt is not None:
        start = scheduled_dt - timedelta(hours=24)
        end = scheduled_dt + timedelta(hours=24)
        row = session.execute(
            text("SELECT id, home_team, away_team FROM matches WHERE home_team=:home AND away_team=:away AND scheduled_utc BETWEEN :start AND :end LIMIT 1"),
            {"home": home_n, "away": away_n, "start": start, "end": end}
        ).fetchone()
        if row:
            return row[0]
        # try fuzzy in window
        candidates = session.execute(
            text("SELECT id, home_team, away_team, scheduled_utc FROM matches WHERE scheduled_utc BETWEEN :start AND :end"),
            {"start": start, "end": end}
        ).fetchall()
        if candidates:
            home_names = [c[1] for c in candidates]
            away_names = [c[2] for c in candidates]
            home_best = difflib.get_close_matches(home_n, home_names, n=1, cutoff=0.55)
            away_best = difflib.get_close_matches(away_n, away_names, n=1, cutoff=0.55)
            if home_best and away_best:
                row = session.execute(
                    text("SELECT id FROM matches WHERE home_team=:home AND away_team=:away AND scheduled_utc BETWEEN :start AND :end LIMIT 1"),
                    {"home": home_best[0], "away": away_best[0], "start": start, "end": end}
                ).fetchone()
                if row:
                    return row[0]

    # 5) global fuzzy fallback
    candidates = session.execute(text("SELECT id, home_team, away_team, scheduled_utc FROM matches ORDER BY scheduled_utc DESC LIMIT 2000")).fetchall()
    if candidates:
        home_names = [c[1] for c in candidates]
        away_names = [c[2] for c in candidates]
        home_best = difflib.get_close_matches(home_n, home_names, n=1, cutoff=0.5)
        away_best = difflib.get_close_matches(away_n, away_names, n=1, cutoff=0.5)
        if home_best and away_best:
            row = session.execute(
                text("SELECT id FROM matches WHERE home_team=:home AND away_team=:away LIMIT 1"),
                {"home": home_best[0], "away": away_best[0]}
            ).fetchone()
            if row:
                return row[0]

    return None


def ingest_sheet(session, sheet):
    rows = sheet.get_all_records()
    grouped = {}
    for r in rows:
        event = (r.get("event_name") or "").strip()
        commence = r.get("commence") or r.get("date") or r.get("commence_date")
        home_name = r.get("home_team") or r.get("home") or None
        away_name = r.get("away_team") or r.get("away") or None
        if not (home_name and away_name) and event:
            if "_" in event:
                parts = event.split("_", 1)
                home_name = home_name or parts[0].strip()
                away_name = away_name or parts[1].strip()
            elif " v " in event.lower():
                parts = event.split(" v ", 1)
                home_name = home_name or parts[0].strip()
                away_name = away_name or parts[1].strip()

        home_n = normalize_team(home_name or "")
        away_n = normalize_team(away_name or "")
        commence_dt, _ = parse_date_to_utc(commence)

        key = (home_n, away_n, commence_dt)
        grouped.setdefault(key, []).append(r)

    updated = 0
    skipped = 0
    for key, rows in grouped.items():
        home_n, away_n, scheduled_dt = key
        best_h, best_d, best_a = best_odds_aggregate(rows)
        if best_h is None and best_d is None and best_a is None:
            skipped += 1
            continue
        match_id = find_match_id(db.session, home_n, away_n, scheduled_dt)
        if match_id:
            db.session.execute(
                text("UPDATE matches SET odds_home=:oh, odds_draw=:od, odds_away=:oa WHERE id=:id"),
                {"oh": best_h, "od": best_d, "oa": best_a, "id": match_id}
            )
            updated += 1
        else:
            # helpful suggestions
            suggestions = []
            if scheduled_dt is not None:
                cands = db.session.execute(
                    text("SELECT id, home_team, away_team, scheduled_utc FROM matches WHERE date(scheduled_utc)=date(:scheduled)"),
                    {"scheduled": scheduled_dt}
                ).fetchall()
                for c in cands[:10]:
                    suggestions.append(f"{c[1]} vs {c[2]} @ {c[3]}")
            logging.warning("No match found for %s vs %s at %s. Suggestions: %s", home_n, away_n, scheduled_dt, suggestions[:5])
            skipped += 1
    if updated:
        db.session.commit()
    return updated, skipped


def main():
    logging.basicConfig(level=logging.INFO)
    if not Path(SERVICE_ACCOUNT_JSON).exists():
        raise SystemExit(f"{SERVICE_ACCOUNT_JSON} not found in project root.")
    scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
    creds = ServiceAccountCredentials.from_json_keyfile_name(SERVICE_ACCOUNT_JSON, scope)
    client = gspread.authorize(creds)
    sheet = client.open(SPREADSHEET_NAME)
    worksheets = {ws.title.lower(): ws for ws in sheet.worksheets()}
    tab_to_league = {
        "epl_odds": "E0",
        "laliga_odds": "SP1",
        "ligue1_odds": "F1",
        "seriea_odds": "I1",
        "bundesliga_odds": "D1"
    }
    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        total_updated = 0
        total_skipped = 0
        for tab, league in tab_to_league.items():
            ws = worksheets.get(tab)
            if not ws:
                logging.info("Tab %s not found, skipping", tab)
                continue
            logging.info("Processing tab %s -> league %s", tab, league)
            updated, skipped = ingest_sheet(db.session, ws)
            total_updated += updated
            total_skipped += skipped
            ev = EventLog(level="INFO", message=f"Odds ingested tab={tab}", meta=json.dumps({"updated": updated, "skipped": skipped}))
            db.session.add(ev)
            db.session.commit()
        logging.info("Odds ingestion complete. updated=%d skipped=%d", total_updated, total_skipped)
    finally:
        ctx.pop()


if __name__ == "__main__":
    main()
