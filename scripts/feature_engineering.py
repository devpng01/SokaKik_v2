# scripts/feature_engineering.py
"""
Build feature matrices for training and prediction.

Save this file to: scripts/feature_engineering.py

Public functions
- build_feature_matrix(session, seasons_include=None, lookbacks=(3,5,10))
    returns DataFrame indexed by match_id with features and target columns
- features_for_match_ids(session, match_ids, lookbacks=(3,5,10))
    returns features DataFrame for prediction on specific upcoming matches

Notes
- All datetimes in DB are naive UTC. This module avoids leakage by shifting past results out of rolling windows with .shift(1) semantics.
- Relies on tables: matches, understat_stats
- Uses app.utils.team_mapping.normalize_team_name_alias for consistent names.
"""
from pathlib import Path
from typing import List, Optional, Tuple
from datetime import timedelta

import pandas as pd
import numpy as np
from sqlalchemy import text

# ensure project importability when run as script
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.utils.team_mapping import normalize_team_name_alias as normalize_team
from app.models import Match, UnderstatTeam

DEFAULT_LOOKBACKS: Tuple[int, ...] = (3, 5, 10)


def _rows_to_dataframe(rows):
    """
    Convert SQLAlchemy Row collection to pandas.DataFrame robustly.
    """
    if not rows:
        return pd.DataFrame()
    records = []
    for r in rows:
        try:
            records.append(dict(r._mapping))
        except Exception:
            records.append(dict(r))
    return pd.DataFrame(records)


def load_matches_df(session, seasons_include: Optional[List[str]] = None) -> pd.DataFrame:
    """
    Load matches from DB into a pandas DataFrame.
    Columns returned: id, league, season, round_number, scheduled_utc, home_team, away_team,
    home_score, away_score, result, odds_home, odds_draw, odds_away
    """
    q = "SELECT id, league, season, round_number, scheduled_utc, home_team, away_team, home_score, away_score, result, odds_home, odds_draw, odds_away FROM matches"
    params = {}
    if seasons_include:
        placeholders = ",".join([f":s{i}" for i in range(len(seasons_include))])
        q += f" WHERE season IN ({placeholders})"
        params = {f"s{i}": seasons_include[i] for i in range(len(seasons_include))}
    rows = session.execute(text(q), params).fetchall()
    df = _rows_to_dataframe(rows)
    if df.empty:
        return df
    df['scheduled_utc'] = pd.to_datetime(df['scheduled_utc'])
    df = df.sort_values('scheduled_utc').reset_index(drop=True)
    df['home_team'] = df['home_team'].apply(normalize_team)
    df['away_team'] = df['away_team'].apply(normalize_team)
    return df


def load_understat_df(session, season: Optional[str] = None) -> pd.DataFrame:
    q = "SELECT league, season, team, xg, xga, xpts, m, w, d, l, g, ga, pts FROM understat_stats"
    params = {}
    if season:
        q += " WHERE season = :season"
        params['season'] = season
    rows = session.execute(text(q), params).fetchall()
    df = _rows_to_dataframe(rows)
    if df.empty:
        return df
    df['team'] = df['team'].apply(normalize_team)
    return df


def _compute_team_perspectives(matches: pd.DataFrame) -> pd.DataFrame:
    """
    Return a DataFrame with rows per match per team (perspective).
    Columns: match_id, team, is_home (bool), gf, ga, pts, scheduled_utc
    """
    records = []
    for _, r in matches.iterrows():
        mid = int(r['id'])
        dt = r['scheduled_utc']
        # home perspective
        home_g = r['home_score'] if pd.notna(r['home_score']) else np.nan
        away_g = r['away_score'] if pd.notna(r['away_score']) else np.nan
        if pd.notna(home_g) and pd.notna(away_g):
            if home_g > away_g:
                home_pts = 3
                away_pts = 0
            elif home_g == away_g:
                home_pts = 1
                away_pts = 1
            else:
                home_pts = 0
                away_pts = 3
        else:
            home_pts = away_pts = np.nan
        records.append({
            "match_id": mid, "team": r['home_team'], "is_home": True,
            "gf": home_g, "ga": away_g, "pts": home_pts, "scheduled_utc": dt
        })
        records.append({
            "match_id": mid, "team": r['away_team'], "is_home": False,
            "gf": away_g, "ga": home_g, "pts": away_pts, "scheduled_utc": dt
        })
    return pd.DataFrame(records)


def _compute_rolling_per_team(matches: pd.DataFrame, lookback: int) -> pd.DataFrame:
    """
    Compute rolling statistics per team for the specified lookback.
    Returns DataFrame with columns: match_id, team, gf_roll, ga_roll, pts_roll, matches_played_roll
    with values shifted to avoid leakage (shift 1).
    """
    persp = _compute_team_perspectives(matches)
    if persp.empty:
        return pd.DataFrame()
    out_records = []
    teams = persp['team'].unique()
    for team in teams:
        team_games = persp[persp['team'] == team].sort_values('scheduled_utc').reset_index(drop=True)
        if team_games.empty:
            continue
        # shift then rolling
        team_games['gf_roll'] = team_games['gf'].shift(1).rolling(window=lookback, min_periods=1).mean()
        team_games['ga_roll'] = team_games['ga'].shift(1).rolling(window=lookback, min_periods=1).mean()
        team_games['pts_roll'] = team_games['pts'].shift(1).rolling(window=lookback, min_periods=1).mean()
        team_games['mp_roll'] = team_games['gf'].shift(1).rolling(window=lookback, min_periods=1).count()
        out_records.append(team_games[['match_id', 'team', 'gf_roll', 'ga_roll', 'pts_roll', 'mp_roll']])
    if not out_records:
        return pd.DataFrame()
    return pd.concat(out_records, ignore_index=True)


def build_feature_matrix(session, seasons_include: Optional[List[str]] = None, lookbacks: Tuple[int, ...] = DEFAULT_LOOKBACKS) -> pd.DataFrame:
    """
    Build full feature matrix for matches in seasons_include (or all if None).
    Returns DataFrame indexed by match id with features and common target columns:
      - target_1x2 (0=home,1=draw,2=away) if home_score/away_score present
      - target_btts (0/1)
      - target_ou25 (0=under,1=over)
    """
    matches = load_matches_df(session, seasons_include)
    if matches.empty:
        return pd.DataFrame()

    feat = matches[['id', 'league', 'season', 'round_number', 'scheduled_utc', 'home_team', 'away_team', 'home_score', 'away_score', 'odds_home', 'odds_draw', 'odds_away']].copy()
    feat.rename(columns={'id': 'match_id'}, inplace=True)
    feat.set_index('match_id', inplace=True)

    # basic derived
    feat['home_goals'] = feat['home_score']
    feat['away_goals'] = feat['away_score']

    # targets
    def _target_1x2(row):
        if pd.isna(row['home_goals']) or pd.isna(row['away_goals']):
            return np.nan
        if row['home_goals'] > row['away_goals']:
            return 0
        if row['home_goals'] == row['away_goals']:
            return 1
        return 2

    feat['target_1x2'] = feat.apply(_target_1x2, axis=1)
    feat['target_btts'] = feat.apply(lambda r: (1 if (pd.notna(r['home_goals']) and pd.notna(r['away_goals']) and r['home_goals'] > 0 and r['away_goals'] > 0) else (0 if pd.notna(r['home_goals']) else np.nan)), axis=1)
    feat['target_ou25'] = feat.apply(lambda r: (1 if (pd.notna(r['home_goals']) and pd.notna(r['away_goals']) and (r['home_goals'] + r['away_goals'] > 2.5)) else (0 if pd.notna(r['home_goals']) else np.nan)), axis=1)

    # rolling features per lookback
    for lb in lookbacks:
        roll_df = _compute_rolling_per_team(matches, lb)
        if roll_df.empty:
            # ensure columns exist
            feat[f'home_gf_roll_{lb}'] = np.nan
            feat[f'home_ga_roll_{lb}'] = np.nan
            feat[f'home_pts_roll_{lb}'] = np.nan
            feat[f'home_mp_roll_{lb}'] = np.nan
            feat[f'away_gf_roll_{lb}'] = np.nan
            feat[f'away_ga_roll_{lb}'] = np.nan
            feat[f'away_pts_roll_{lb}'] = np.nan
            feat[f'away_mp_roll_{lb}'] = np.nan
            feat[f'gf_diff_roll_{lb}'] = np.nan
            feat[f'ga_diff_roll_{lb}'] = np.nan
            feat[f'pts_diff_roll_{lb}'] = np.nan
            continue

        # create lookup dicts
        home_gf = {}
        home_ga = {}
        home_pts = {}
        home_mp = {}
        away_gf = {}
        away_ga = {}
        away_pts = {}
        away_mp = {}

        for _, r in roll_df.iterrows():
            mid = int(r['match_id'])
            team = r['team']
            # determine if team was home in that match (matches DF has info)
            mrow = matches[matches['id'] == mid]
            if mrow.empty:
                continue
            mrow = mrow.iloc[0]
            if mrow['home_team'] == team:
                home_gf[mid] = r['gf_roll']; home_ga[mid] = r['ga_roll']; home_pts[mid] = r['pts_roll']; home_mp[mid] = r['mp_roll']
            else:
                away_gf[mid] = r['gf_roll']; away_ga[mid] = r['ga_roll']; away_pts[mid] = r['pts_roll']; away_mp[mid] = r['mp_roll']

        feat[f'home_gf_roll_{lb}'] = feat.index.to_series().map(home_gf).astype(float)
        feat[f'home_ga_roll_{lb}'] = feat.index.to_series().map(home_ga).astype(float)
        feat[f'home_pts_roll_{lb}'] = feat.index.to_series().map(home_pts).astype(float)
        feat[f'home_mp_roll_{lb}'] = feat.index.to_series().map(home_mp).astype(float)
        feat[f'away_gf_roll_{lb}'] = feat.index.to_series().map(away_gf).astype(float)
        feat[f'away_ga_roll_{lb}'] = feat.index.to_series().map(away_ga).astype(float)
        feat[f'away_pts_roll_{lb}'] = feat.index.to_series().map(away_pts).astype(float)
        feat[f'away_mp_roll_{lb}'] = feat.index.to_series().map(away_mp).astype(float)

        feat[f'gf_diff_roll_{lb}'] = feat[f'home_gf_roll_{lb}'] - feat[f'away_gf_roll_{lb}']
        feat[f'ga_diff_roll_{lb}'] = feat[f'home_ga_roll_{lb}'] - feat[f'away_ga_roll_{lb}']
        feat[f'pts_diff_roll_{lb}'] = feat[f'home_pts_roll_{lb}'] - feat[f'away_pts_roll_{lb}']

    # Understat season-level features
    us = load_understat_df(session)
    if not us.empty:
        # index by (season, team)
        us_idx = us.set_index(['season', 'team'])
        def us_lookup(season, team, col):
            try:
                return us_idx.loc[(season, normalize_team(team)), col]
            except Exception:
                return np.nan
        # iterate matches to build columns
        home_xg = []; home_xga = []; home_xpts = []
        away_xg = []; away_xga = []; away_xpts = []
        for mid, row in matches.set_index('id').iterrows():
            season = row['season']
            home_xg.append(us_lookup(season, row['home_team'], 'xg'))
            home_xga.append(us_lookup(season, row['home_team'], 'xga'))
            home_xpts.append(us_lookup(season, row['home_team'], 'xpts'))
            away_xg.append(us_lookup(season, row['away_team'], 'xg'))
            away_xga.append(us_lookup(season, row['away_team'], 'xga')
                            )
            away_xpts.append(us_lookup(season, row['away_team'], 'xpts'))
        feat['home_xg_season'] = pd.Series(home_xg, index=matches['id']).reindex(feat.index)
        feat['home_xga_season'] = pd.Series(home_xga, index=matches['id']).reindex(feat.index)
        feat['home_xpts_season'] = pd.Series(home_xpts, index=matches['id']).reindex(feat.index)
        feat['away_xg_season'] = pd.Series(away_xg, index=matches['id']).reindex(feat.index)
        feat['away_xga_season'] = pd.Series(away_xga, index=matches['id']).reindex(feat.index)
        feat['away_xpts_season'] = pd.Series(away_xpts, index=matches['id']).reindex(feat.index)
        feat['xg_diff_season'] = feat['home_xg_season'] - feat['away_xg_season']
        feat['xga_diff_season'] = feat['home_xga_season'] - feat['away_xga_season']
        feat['xpts_diff_season'] = feat['home_xpts_season'] - feat['away_xpts_season']
    else:
        feat['home_xg_season'] = np.nan
        feat['away_xg_season'] = np.nan
        feat['xg_diff_season'] = np.nan

    # Odds-derived features
    feat['implied_home'] = feat['odds_home'].apply(lambda o: (1.0 / o) if pd.notna(o) and o > 0 else np.nan)
    feat['implied_draw'] = feat['odds_draw'].apply(lambda o: (1.0 / o) if pd.notna(o) and o > 0 else np.nan)
    feat['implied_away'] = feat['odds_away'].apply(lambda o: (1.0 / o) if pd.notna(o) and o > 0 else np.nan)

    def _normalize_row_implied(row):
        vals = [v for v in (row['implied_home'], row['implied_draw'], row['implied_away']) if pd.notna(v)]
        s = sum(vals) if vals else np.nan
        if pd.isna(s) or s == 0:
            return pd.Series([np.nan, np.nan, np.nan])
        return pd.Series([row['implied_home'] / s if pd.notna(row['implied_home']) else np.nan,
                          row['implied_draw'] / s if pd.notna(row['implied_draw']) else np.nan,
                          row['implied_away'] / s if pd.notna(row['implied_away']) else np.nan])

    feat[['implied_home_norm', 'implied_draw_norm', 'implied_away_norm']] = feat.apply(_normalize_row_implied, axis=1)

    # promoted flags (use team mapping set from earlier)
    promoted = set([normalize_team(t) for t in ("Hamburger SV", "Leeds United", "Pisa")])
    feat['is_promoted_home'] = feat['home_team'].apply(lambda t: 1 if normalize_team(t) in promoted else 0)
    feat['is_promoted_away'] = feat['away_team'].apply(lambda t: 1 if normalize_team(t) in promoted else 0)

    # days rest: compute previous match date per team
    last_date = {}
    days_rest_home = {}
    days_rest_away = {}
    for _, r in matches.iterrows():
        mid = int(r['id'])
        home = r['home_team']; away = r['away_team']; dt = r['scheduled_utc']
        prev = last_date.get(home)
        days_rest_home[mid] = (dt - prev).days if prev is not None else np.nan
        last_date[home] = dt
        prev = last_date.get(away)
        days_rest_away[mid] = (dt - prev).days if prev is not None else np.nan
        last_date[away] = dt
    feat['days_rest_home'] = feat.index.to_series().map(days_rest_home).astype(float)
    feat['days_rest_away'] = feat.index.to_series().map(days_rest_away).astype(float)
    feat['days_rest_diff'] = feat['days_rest_home'] - feat['days_rest_away']

    # housekeeping: ensure deterministic order and return
    feat = feat.sort_index()
    return feat


def features_for_match_ids(session, match_ids: List[int], lookbacks: Tuple[int, ...] = DEFAULT_LOOKBACKS) -> pd.DataFrame:
    """
    Build features for a subset of matches (upcoming fixtures).
    This loads historical matches up to each fixture date to compute lookback stats correctly.
    For simplicity this implementation builds the full matrix for relevant seasons and returns rows matching match_ids.
    """
    if not match_ids:
        return pd.DataFrame()
    # get seasons for provided match ids
    rows = session.execute(text("SELECT DISTINCT season FROM matches WHERE id IN (%s)" % ",".join(map(str, match_ids)))).fetchall()
    seasons = [r[0] for r in rows] if rows else None
    full = build_feature_matrix(session, seasons_include=seasons, lookbacks=lookbacks)
    if full.empty:
        return pd.DataFrame()
    return full.loc[full.index.isin(match_ids)].copy()


if __name__ == "__main__":
    # quick manual test when run directly
    from app import create_app, db
    app = create_app(); ctx = app.app_context(); ctx.push()
    sess = db.session
    print("Building feature matrix (sample)...")
    df = build_feature_matrix(sess, seasons_include=None, lookbacks=(3,5))
    print("shape:", df.shape)
    print(df.filter(regex="home_gf_roll|away_gf_roll|xg_diff_season|implied_home").head().to_string())
    ctx.pop()
