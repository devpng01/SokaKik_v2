# scripts/eval_calibration_timeseries.py
"""
Time-series calibration and performance evaluation.

Computes per-round and overall metrics for 1X2 predictions:
 - multi-class log loss (sklearn.log_loss)
 - Brier score (per-class average and total)
 - Accuracy (top-1)

Usage (project root, venv active):
  python .\scripts\eval_calibration_timeseries.py --market 1X2 [--model MODEL_NAME] [--season SEASON] [--league LEAGUE] [--out metrics.csv]

Notes
- If --model is provided, only predictions with that model_version are used.
- Uses rows from predictions joined to matches; only matches with non-null results are evaluated.
- Writes results CSV and appends an EventLog entry.
"""
from pathlib import Path
import argparse
import json
import sqlite3
import math
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss, accuracy_score, brier_score_loss

# ensure project importability
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import EventLog

DB_PATH = Path("data") / "sokakik.db"

def fetch_data(conn, market="1X2", model_name=None, season=None, league=None):
    params = {"market": market}
    q = """
    SELECT p.id AS pred_id, p.match_id, p.model_version, p.prob_home, p.prob_draw, p.prob_away,
           m.league, m.season, m.round_number, m.home_team, m.away_team, m.home_score, m.away_score
    FROM predictions p
    JOIN matches m ON p.match_id = m.id
    WHERE p.market = :market
      AND m.home_score IS NOT NULL
      AND m.away_score IS NOT NULL
    """
    if model_name:
        q += " AND p.model_version = :model_version"
        params["model_version"] = model_name
    if season:
        q += " AND m.season = :season"
        params["season"] = season
    if league:
        q += " AND m.league = :league"
        params["league"] = league
    q += " ORDER BY m.season, m.league, m.round_number, m.scheduled_utc"
    rows = conn.execute(q, params).fetchall()
    if not rows:
        return pd.DataFrame()
    # convert rows to DataFrame reliably
    records = []
    for r in rows:
        try:
            rec = dict(r._mapping)
        except Exception:
            rec = dict(r)
        records.append(rec)
    df = pd.DataFrame(records)
    return df

def true_label(row):
    h = row["home_score"]; a = row["away_score"]
    if h > a:
        return 0
    if h == a:
        return 1
    return 2

def compute_round_metrics(df_round):
    """
    df_round: DataFrame for one round (multiple matches) with probs and true labels
    Returns dict with metrics
    """
    y_true = df_round.apply(true_label, axis=1).values
    probs = df_round[["prob_home","prob_draw","prob_away"]].fillna(0.0).values
    # guard: ensure probabilities sum > 0; if all zeros, replace uniform
    row_sums = probs.sum(axis=1)
    zero_rows = (row_sums == 0)
    if zero_rows.any():
        probs[zero_rows] = np.array([1/3,1/3,1/3])
    # log loss
    try:
        ll = float(log_loss(y_true, probs, labels=[0,1,2]))
    except Exception:
        ll = float("nan")
    # accuracy
    preds = np.argmax(probs, axis=1)
    acc = float(accuracy_score(y_true, preds))
    # Brier: compute per-class then average
    brier_per_class = []
    for k in range(3):
        # binary true vector for class k
        yk = (y_true == k).astype(int)
        pk = probs[:, k]
        try:
            b = float(brier_score_loss(yk, pk))
        except Exception:
            b = float("nan")
        brier_per_class.append(b)
    brier_avg = float(np.nanmean(brier_per_class))
    return {"log_loss": ll, "accuracy": acc, "brier_avg": brier_avg, "brier_h": brier_per_class[0], "brier_d": brier_per_class[1], "brier_a": brier_per_class[2], "n_matches": int(len(df_round))}

def run_evaluation(conn, market="1X2", model_name=None, season=None, league=None):
    df = fetch_data(conn, market=market, model_name=model_name, season=season, league=league)
    if df.empty:
        return None, "No evaluated predictions found for the given filters"
    # add true label column and convenient index
    df["true_label"] = df.apply(true_label, axis=1)
    # group by season, league, round_number (round_number can be null; filter those out)
    df_valid_rounds = df[df["round_number"].notna()].copy()
    if df_valid_rounds.empty:
        return None, "No matches with round_number available - cannot run per-round time-series eval"
    groups = df_valid_rounds.groupby(["season","league","round_number"], sort=True)
    rows = []
    for (s, l, r), grp in groups:
        metrics = compute_round_metrics(grp)
        row = {"season": s, "league": l, "round_number": int(r)}
        row.update(metrics)
        rows.append(row)
    result_df = pd.DataFrame(rows).sort_values(["season","league","round_number"]).reset_index(drop=True)
    # overall aggregated metrics (across all evaluated rows)
    overall = compute_round_metrics(df_valid_rounds)
    return result_df, overall

def save_results(df_rounds, overall, out_path: Path):
    out_path.parent.mkdir(parents=True, exist_ok=True)
    # write per-round
    df_rounds.to_csv(out_path, index=False)
    # append overall as JSON into companion file
    meta_path = out_path.with_suffix(".meta.json")
    meta = {"overall": overall, "generated_at": datetime.utcnow().isoformat()}
    meta_path.write_text(json.dumps(meta), encoding="utf-8")
    return out_path, meta_path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--market", default="1X2")
    parser.add_argument("--model", help="model_version to filter (optional)")
    parser.add_argument("--season", help="season to filter (optional)")
    parser.add_argument("--league", help="league code to filter (optional)")
    parser.add_argument("--out", default="metrics_1x2_by_round.csv")
    args = parser.parse_args()

    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    df_rounds, msg_or_overall = run_evaluation(conn, market=args.market, model_name=args.model, season=args.season, league=args.league)
    if df_rounds is None:
        print("No data:", msg_or_overall)
        return

    out_file = Path(args.out)
    out_path, meta_path = save_results(df_rounds, msg_or_overall, out_file)
    # write EventLog entry
    app = create_app(); ctx = app.app_context(); ctx.push()
    try:
        sess = db.session
        info = {"rows": int(len(df_rounds)), "out": str(out_path), "meta": str(meta_path)}
        sess.add(EventLog(level="INFO", message="Calibration timeseries eval", meta=json.dumps(info)))
        sess.commit()
    finally:
        ctx.pop()

    print("Wrote per-round CSV:", out_path)
    print("Wrote meta JSON:", meta_path)
    print("Overall metrics:", msg_or_overall)

if __name__ == "__main__":
    main()
