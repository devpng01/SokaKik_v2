# scripts/inspect_and_eval_predictions.py
"""
Inspect predictions, check which have results, and run a permissive evaluation.

Usage:
  python .\scripts\inspect_and_eval_predictions.py            # prints summary + permissive eval
  python .\scripts\inspect_and_eval_predictions.py --save csv  # also write per-round CSV (metrics_by_round.csv)
  python .\scripts\inspect_and_eval_predictions.py --season 2024-2025 --league E0
    # run per-round eval restricted to that season+league (falls back to permissive eval if no rounds)

What it prints:
- Latest predictions with whether their matches have results
- Count of predictions with results
- Table of (season, league, round) with number of predictions and number completed
- Permissive evaluation across all predictions with results (logloss, accuracy, per-class Brier)
- If season+league provided and completed rounds exist, per-round metrics written to CSV (and printed summary)
"""
import argparse
import json
import sqlite3
from pathlib import Path
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.metrics import log_loss, accuracy_score, brier_score_loss

DB = Path("data") / "sokakik.db"

def connect():
    if not DB.exists():
        raise SystemExit(f"Database not found: {DB}")
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    return conn

def latest_predictions_with_results(conn, limit=200):
    q = """
    SELECT p.id AS pred_id, p.match_id, p.model_version, p.prob_home, p.prob_draw, p.prob_away,
           m.season, m.league, m.round_number, m.home_team, m.away_team, m.home_score, m.away_score, p.created_at
    FROM predictions p JOIN matches m ON p.match_id=m.id
    ORDER BY p.created_at DESC
    LIMIT :limit
    """
    rows = conn.execute(q, {"limit": limit}).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["has_result"] = (d["home_score"] is not None and d["away_score"] is not None)
        out.append(d)
    return out

def count_predictions_with_results(conn):
    q = """
    SELECT COUNT(1) as cnt FROM predictions p JOIN matches m ON p.match_id=m.id
    WHERE m.home_score IS NOT NULL AND m.away_score IS NOT NULL
    """
    return conn.execute(q).fetchone()["cnt"]

def seasons_rounds_summary(conn):
    q = """
    SELECT m.season, m.league, m.round_number,
           COUNT(p.id) as n_preds,
           SUM(CASE WHEN m.home_score IS NOT NULL AND m.away_score IS NOT NULL THEN 1 ELSE 0 END) as n_completed
    FROM predictions p JOIN matches m ON p.match_id=m.id
    GROUP BY m.season, m.league, m.round_number
    ORDER BY m.season DESC, m.league, m.round_number
    """
    rows = conn.execute(q).fetchall()
    df = pd.DataFrame([dict(r) for r in rows])
    return df

def permissive_eval(conn):
    q = """
    SELECT p.prob_home, p.prob_draw, p.prob_away, m.home_score, m.away_score
    FROM predictions p JOIN matches m ON p.match_id=m.id
    WHERE m.home_score IS NOT NULL AND m.away_score IS NOT NULL
    """
    df = pd.read_sql_query(q, conn)
    if df.empty:
        return None
    y_true = df.apply(lambda r: 0 if r.home_score>r.away_score else (1 if r.home_score==r.away_score else 2), axis=1).values
    probs = df[['prob_home','prob_draw','prob_away']].fillna(0.0).values
    # handle zero rows
    s = probs.sum(axis=1)
    if (s == 0).any():
        probs[s==0] = np.array([1/3,1/3,1/3])
    try:
        ll = float(log_loss(y_true, probs, labels=[0,1,2]))
    except Exception:
        ll = float("nan")
    preds = probs.argmax(axis=1)
    acc = float(accuracy_score(y_true, preds))
    brier = [float(brier_score_loss((y_true==k).astype(int), probs[:,k])) for k in range(3)]
    brier_avg = float(np.mean(brier))
    return {"n": len(df), "logloss": ll, "accuracy": acc, "brier_avg": brier_avg, "brier": brier}

def per_round_metrics(conn, season=None, league=None):
    # gather predictions joined to matches where results exist and round_number present
    q = """
    SELECT p.prob_home, p.prob_draw, p.prob_away, m.home_score, m.away_score, m.season, m.league, m.round_number
    FROM predictions p JOIN matches m ON p.match_id=m.id
    WHERE m.home_score IS NOT NULL AND m.away_score IS NOT NULL AND m.round_number IS NOT NULL
    """
    params = {}
    if season:
        q += " AND m.season = :season"
        params["season"] = season
    if league:
        q += " AND m.league = :league"
        params["league"] = league
    q += " ORDER BY m.season, m.league, m.round_number"
    df = pd.read_sql_query(q, conn, params=params)
    if df.empty:
        return None
    def true_label_row(r):
        return 0 if r.home_score>r.away_score else (1 if r.home_score==r.away_score else 2)
    df["true_label"] = df.apply(true_label_row, axis=1)
    groups = df.groupby(["season","league","round_number"], sort=True)
    rows = []
    for (s,l,rn), grp in groups:
        y = grp["true_label"].values
        probs = grp[["prob_home","prob_draw","prob_away"]].fillna(0.0).values
        # normalize zero rows
        ssum = probs.sum(axis=1)
        if (ssum==0).any():
            probs[ssum==0] = np.array([1/3,1/3,1/3])
        try:
            ll = float(log_loss(y, probs, labels=[0,1,2]))
        except Exception:
            ll = float("nan")
        preds = probs.argmax(axis=1)
        acc = float(accuracy_score(y, preds))
        brier = [float(brier_score_loss((y==k).astype(int), probs[:,k])) for k in range(3)]
        brier_avg = float(np.mean(brier))
        rows.append({"season": s, "league": l, "round_number": int(rn), "n_matches": len(grp), "log_loss": ll, "accuracy": acc, "brier_avg": brier_avg, "brier_h": brier[0], "brier_d": brier[1], "brier_a": brier[2]})
    out_df = pd.DataFrame(rows).sort_values(["season","league","round_number"]).reset_index(drop=True)
    return out_df

def save_metrics(df, out_path):
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(out_path, index=False)
    return out_path

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", choices=["csv"], help="Save per-round metrics to CSV")
    parser.add_argument("--season", help="Filter per-round eval to season (optional)")
    parser.add_argument("--league", help="Filter per-round eval to league (optional)")
    args = parser.parse_args()

    conn = connect()
    print("Latest predictions (recent):")
    latest = latest_predictions_with_results(conn, limit=50)
    for r in latest[:20]:
        print(json.dumps({k: r[k] for k in ("pred_id","match_id","home_team","away_team","season","league","round_number","has_result","created_at")}, default=str))
    print()

    cnt = count_predictions_with_results(conn)
    print("Predictions with results available:", cnt)
    print()

    print("Season/League/Round summary (first 40 rows):")
    sr = seasons_rounds_summary(conn)
    if sr.empty:
        print("None")
    else:
        print(sr.head(40).to_string(index=False))
    print()

    # permissive overall evaluation
    pe = permissive_eval(conn)
    if pe is None:
        print("Permissive evaluation: No predictions with match results found.")
    else:
        print("Permissive evaluation across all predictions with results:")
        print(json.dumps(pe, indent=2))
    print()

    # per-round metrics if requested (season/league provided or always attempt)
    pr = per_round_metrics(conn, season=args.season, league=args.league)
    if pr is None or pr.empty:
        print("Per-round metrics: none available for the requested filters (need matches with results and round_number).")
    else:
        print("Per-round metrics (first 40 rows):")
        print(pr.head(40).to_string(index=False))
        if args.save == "csv":
            out = save_metrics(pr, "metrics_by_round.csv")
            print("Saved per-round CSV ->", out)

    conn.close()

if __name__ == "__main__":
    import argparse
    main()
