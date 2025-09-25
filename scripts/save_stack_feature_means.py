# scripts/save_stack_feature_means.py
"""
Compute and save per-column means for the stacked calibrator input used in train_baseline_1x2.
Writes models/feature_means_1x2.json as a list matching the calibrator input order:
 [lgb_probs_class0_mean, lgb_probs_class1_mean, lgb_probs_class2_mean,
  poisson_ph_mean, poisson_pd_mean, poisson_pa_mean,
  implied_home_mean, implied_draw_mean, implied_away_mean]
Run after training.
"""
import json
from pathlib import Path
import numpy as np
import joblib
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from scripts.feature_engineering import build_feature_matrix
from scripts.train_baseline_1x2 import fit_poisson_params, poisson_probs_for_fixture

MODEL_DIR = Path("models")
OUT = MODEL_DIR / "feature_means_1x2.json"

def main():
    app = create_app(); ctx = app.app_context(); ctx.push()
    try:
        sess = db.session
        # Use same seasons used in training (adjust if needed)
        # Here we attempt to infer seasons from DB (use all seasons)
        df = build_feature_matrix(sess, seasons_include=None, lookbacks=(3,5,10))
        if df.empty:
            raise SystemExit("No feature matrix found to compute means.")
        # Use same pipeline as training to produce stacking columns
        # Load poisson params from models
        params = joblib.load(MODEL_DIR / "poisson_params.json")
        # load LGB models and compute their averaged training probs on df
        lgb_models = joblib.load(MODEL_DIR / "lgb_1x2.pkl")
        X_for_lgb = df[[c for c in df.columns if c in (json.loads((MODEL_DIR/"feature_cols_1x2.json").read_text()) if (MODEL_DIR/"feature_cols_1x2.json").exists() else df.columns)]].fillna(0.0).values
        preds_list = []
        for m in lgb_models:
            p = m.predict(X_for_lgb)
            p = np.asarray(p)
            if p.ndim == 1:
                raise SystemExit("Unexpected 1-D LGB predict during mean computation.")
            preds_list.append(p)
        lgb_probs = np.mean(np.stack(preds_list, axis=0), axis=0)
        # poisson probs
        poisson_rows = []
        for _, r in df.iterrows():
            ph = poisson_probs_for_fixture(params, r['home_team'], r['away_team'])
            poisson_rows.append([ph['ph'], ph['pd'], ph['pa']])
        poisson_arr = np.array(poisson_rows)
        # implied norms
        implied = df[['implied_home_norm','implied_draw_norm','implied_away_norm']].fillna(0.0).values
        # compute column means in same order used by calibrator stacking
        # order: lgb probs (3 cols), poisson (3 cols), implied (3 cols)
        col_means = []
        col_means.extend(list(np.nanmean(lgb_probs, axis=0)))
        col_means.extend(list(np.nanmean(poisson_arr, axis=0)))
        col_means.extend(list(np.nanmean(implied, axis=0)))
        # save
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(col_means), encoding="utf-8")
        print("Saved feature means ->", OUT)
    finally:
        ctx.pop()

if __name__ == "__main__":
    main()
