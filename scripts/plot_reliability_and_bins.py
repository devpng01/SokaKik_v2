# scripts/plot_reliability_and_bins.py
"""
Generate reliability diagrams and decile calibration CSVs per season+league.

Usage:
  python .\scripts\plot_reliability_and_bins.py                # all seasons/leagues
  python .\scripts\plot_reliability_and_bins.py --model NAME   # filter by model_version
  python .\scripts\plot_reliability_and_bins.py --out reports/custom_calib_dir

Outputs:
 - reports/calibration/{season}_{league}.png
 - reports/calibration/{season}_{league}_bins.csv
 - EventLog entry in DB
"""
from pathlib import Path
import argparse, json
import sqlite3
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

# ensure backend imports for EventLog
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app, db
from app.models import EventLog

DEFAULT_OUT = Path("reports") / "calibration"

def load_predictions(conn, model_name=None):
    params = {}
    q = """
    SELECT p.prob_home, p.prob_draw, p.prob_away, m.home_score, m.away_score, m.season, m.league
    FROM predictions p JOIN matches m ON p.match_id = m.id
    WHERE m.home_score IS NOT NULL AND m.away_score IS NOT NULL
    """
    if model_name:
        q += " AND p.model_version = :model"
        params["model"] = model_name
    rows = conn.execute(q, params).fetchall()
    if not rows:
        return pd.DataFrame()
    recs = []
    for r in rows:
        try:
            recs.append(dict(r._mapping))
        except Exception:
            recs.append(dict(r))
    df = pd.DataFrame(recs)
    return df

def compute_bins(df, n_bins=10):
    # returns dict with bin centers, predicted_means and observed_freqs per class
    # flatten to deciles by predicted probability for each class separately
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    results = {}
    classes = [("home","prob_home"), ("draw","prob_draw"), ("away","prob_away")]
    for lbl, col in classes:
        series = df[col].fillna(0.0).values
        true = ((df['home_score'] > df['away_score']).astype(int) if lbl=="home"
                else ((df['home_score'] == df['away_score']).astype(int) if lbl=="draw"
                      else (df['home_score'] < df['away_score']).astype(int)))
        preds = series
        # assign bins by predicted prob
        inds = np.digitize(preds, bins) - 1
        bin_centers = []
        pred_means = []
        obs_freq = []
        counts = []
        for i in range(n_bins):
            mask = inds == i
            cnt = int(mask.sum())
            counts.append(cnt)
            if cnt == 0:
                pred_means.append(np.nan); obs_freq.append(np.nan)
            else:
                pred_means.append(float(preds[mask].mean()))
                obs_freq.append(float(true[mask].mean()))
            bin_centers.append(float((bins[i] + bins[i+1]) / 2.0))
        results[lbl] = {"bin_centers": bin_centers, "pred_mean": pred_means, "obs_freq": obs_freq, "counts": counts}
    return results

def plot_reliability(results, season, league, out_path: Path):
    fig, axes = plt.subplots(2, 1, figsize=(8, 7), gridspec_kw={"height_ratios":[3,1]})
    ax = axes[0]
    colors = {"home":"tab:blue","draw":"tab:orange","away":"tab:green"}
    # plot reference diagonal
    ax.plot([0,1],[0,1], color="gray", linestyle="--", linewidth=1)
    for lbl in ("home","draw","away"):
        r = results[lbl]
        x = np.array(r["bin_centers"])
        y = np.array(r["obs_freq"], dtype=np.float64)
        ax.plot(x, y, marker="o", label=lbl.capitalize(), color=colors[lbl])
    ax.set_xlim(0,1); ax.set_ylim(0,1)
    ax.set_xlabel("Predicted probability")
    ax.set_ylabel("Observed frequency")
    ax.legend()
    ax.grid(alpha=0.2)
    # histogram
    ax2 = axes[1]
    for lbl in ("home","draw","away"):
        vals = np.array(results[lbl]["pred_mean"], dtype=np.float64)
        # expand counts for histogram: use the raw predictions instead for better histogram
    # reuse original preds histogram: plot stacked histograms
    # (we will draw three semi-transparent histograms using df values)
    # caller ensures df in closure by passing it; as workaround we won't draw stacked counts here
    ax2.set_xlabel("Predicted probability distribution (over decile means)")
    ax2.set_yticks([])
    plt.suptitle(f"Reliability diagram — {season} {league}")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.tight_layout(rect=[0,0,1,0.96])
    plt.savefig(out_path)
    plt.close(fig)

def save_bins_csv(results, df, season, league, out_csv: Path):
    # create a tidy CSV where each row is season, league, class, bin, pred_mean, obs_freq, count
    rows = []
    for cls in ("home","draw","away"):
        r = results[cls]
        for i, (center, pm, of, cnt) in enumerate(zip(r["bin_centers"], r["pred_mean"], r["obs_freq"], r["counts"])):
            rows.append({"season":season,"league":league,"class":cls,"bin":i,"bin_center":center,"pred_mean":pm,"obs_freq":of,"count":cnt})
    out_df = pd.DataFrame(rows)
    out_csv.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(out_csv, index=False)
    return out_csv

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--model", help="model_version filter (optional)")
    p.add_argument("--out", help="output base directory", default=str(DEFAULT_OUT))
    args = p.parse_args()
    out_base = Path(args.out)

    conn = sqlite3.connect(str(Path("data")/"sokakik.db"))
    conn.row_factory = sqlite3.Row

    df = load_predictions(conn, model_name=args.model)
    if df.empty:
        print("No predictions with results available to plot.")
        return

    # group by season+league
    groups = df.groupby(["season","league"])
    written = []
    for (season, league), grp in groups:
        results = compute_bins(grp, n_bins=10)
        out_png = out_base / f"{season}_{league}.png"
        # plot reliability: we need actual preds for hist - implement modest plot with lines only
        # create a simple plot: observed vs predicted means per class
        fig, ax = plt.subplots(figsize=(6,5))
        ax.plot([0,1],[0,1], color="gray", linestyle="--", linewidth=1)
        colors = {"home":"tab:blue","draw":"tab:orange","away":"tab:green"}
        for cls in ("home","draw","away"):
            r = results[cls]
            x = np.array(r["bin_centers"])
            y = np.array(r["obs_freq"], dtype=np.float64)
            ax.plot(x, y, marker="o", label=cls.capitalize(), color=colors[cls])
        ax.set_xlim(0,1); ax.set_ylim(0,1)
        ax.set_xlabel("Predicted probability")
        ax.set_ylabel("Observed frequency")
        ax.set_title(f"Reliability — {season} {league}")
        ax.legend()
        out_png.parent.mkdir(parents=True, exist_ok=True)
        fig.tight_layout()
        fig.savefig(out_png)
        plt.close(fig)

        out_csv = out_base / f"{season}_{league}_bins.csv"
        save_bins_csv(results, grp, season, league, out_csv)
        written.append({"season":season,"league":league,"png":str(out_png),"csv":str(out_csv)})

    # log EventLog
    app = create_app(); ctx = app.app_context(); ctx.push()
    try:
        sess = db.session
        sess.add(EventLog(level="INFO", message="Calibration plots generated", meta=json.dumps({"written":written})[:2000]))
        sess.commit()
    finally:
        ctx.pop()

    print("Wrote", len(written), "calibration PNG+CSV pairs to", out_base)

if __name__ == "__main__":
    import argparse
    main()
