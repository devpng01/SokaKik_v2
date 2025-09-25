# scripts/predict_batch.py
"""
Generate predictions for upcoming fixtures and identify value bets.

Features:
 - Loads latest model artifacts (models/lgb_1x2.pkl, poisson_params.json, calibrator_1x2.pkl)
 - Builds features for upcoming matches (round_number not None and no result)
 - Computes Poisson probs, LGB ensemble probs, stacked calibrated probs
 - Computes implied probs and EV and decides value bets
 - Writes Prediction and ValueBet rows to DB (default)
 - Or, with --dry-run, writes CSVs to --out-dir and performs no DB writes

Usage:
  python .\scripts\predict_batch.py --round 5
  python .\scripts\predict_batch.py --round 5 --dry-run --out-dir reports/predictions
"""
from pathlib import Path
import argparse
import json
import joblib
import numpy as np
import pandas as pd
from datetime import datetime

# project importability
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import text
from app import create_app, db
from app.models import Prediction, ValueBet, ModelVersion, EventLog
from scripts.feature_engineering import features_for_match_ids
from app.utils.odds import normalize_implied_probs, kelly_fraction
from scripts.train_baseline_1x2 import poisson_probs_for_fixture

MODEL_DIR = Path("models")
FEATURE_COLS_FILE = MODEL_DIR / "feature_cols_1x2.json"
FEATURE_MEANS_FILE = MODEL_DIR / "feature_means_1x2.json"

EV_THRESHOLD_HIGH = 0.08
EV_THRESHOLD_MED = 0.05
EV_THRESHOLD_LOW = 0.02


def load_models():
    lgb_models = joblib.load(MODEL_DIR / "lgb_1x2.pkl")
    poisson_params = joblib.load(MODEL_DIR / "poisson_params.json")
    calibrator = joblib.load(MODEL_DIR / "calibrator_1x2.pkl")
    return lgb_models, poisson_params, calibrator


def load_feature_cols():
    if FEATURE_COLS_FILE.exists():
        return json.loads(FEATURE_COLS_FILE.read_text(encoding="utf-8"))
    return None


def load_feature_means():
    if FEATURE_MEANS_FILE.exists():
        return json.loads(FEATURE_MEANS_FILE.read_text(encoding="utf-8"))
    return None


def ensemble_lgb_predict(lgb_models, X):
    preds = np.vstack([m.predict(X) for m in lgb_models]).mean(axis=0)
    return preds


def align_features_for_lgb(feat_df, feature_cols):
    """Return numpy array with columns aligned to feature_cols. Missing filled with 0.0."""
    candidate = feat_df.select_dtypes(include=[np.number]).copy()
    if feature_cols:
        for c in feature_cols:
            if c not in candidate.columns:
                candidate[c] = 0.0
        drop_cols = [c for c in candidate.columns if c not in feature_cols]
        if drop_cols:
            candidate = candidate.drop(columns=drop_cols)
        candidate = candidate[feature_cols]
    return candidate.fillna(0.0).values


def compute_and_store(match_rows, lgb_models, poisson_params, calibrator, sess, model_name, dry_run=False, out_dir=None):
    created_preds = 0
    created_vbets = 0
    preds_export = []
    vbets_export = []

    feature_cols = load_feature_cols()
    feature_means = load_feature_means()

    for mid, row in match_rows.iterrows():
        feat = features_for_match_ids(sess, [int(mid)])
        if feat.empty:
            continue

        X_for_lgb = align_features_for_lgb(feat, feature_cols)
        lgb_preds = ensemble_lgb_predict(lgb_models, X_for_lgb)
        if lgb_preds.ndim == 1:
            lgb_preds = lgb_preds.reshape(1, -1)

        # Poisson
        p = poisson_probs_for_fixture(poisson_params, row['home_team'], row['away_team'])
        poisson_vec = np.array([[p['ph'], p['pd'], p['pa']]])

        implied_vec = np.array([[feat.iloc[0].get('implied_home_norm', 0.0),
                                 feat.iloc[0].get('implied_draw_norm', 0.0),
                                 feat.iloc[0].get('implied_away_norm', 0.0)]])

        stack_X = np.hstack([lgb_preds, poisson_vec, implied_vec]).astype(float)
        if np.isnan(stack_X).any():
            if feature_means and isinstance(feature_means, list) and len(feature_means) == stack_X.shape[1]:
                for j in range(stack_X.shape[1]):
                    if np.isnan(stack_X[0, j]):
                        stack_X[0, j] = feature_means[j]
                imputed_strategy = "means_file"
            else:
                stack_X = np.nan_to_num(stack_X, nan=0.0)
                imputed_strategy = "zero_fill"
            try:
                sess.add(EventLog(
                    level="INFO",
                    message="Calibration input imputed",
                    meta=json.dumps({"strategy": imputed_strategy, "match_id": int(mid)})
                ))
                sess.commit()
            except Exception:
                sess.rollback()

        final_probs = calibrator.predict_proba(stack_X)[0]
        ph, pd, pa = final_probs.tolist()

        pred_record = {
            "match_id": int(mid),
            "model_version": model_name,
            "prob_home": float(ph),
            "prob_draw": float(pd),
            "prob_away": float(pa),
            "created_at": datetime.utcnow().isoformat()
        }

        implied = normalize_implied_probs({
            "home": row.get("odds_home"),
            "draw": row.get("odds_draw"),
            "away": row.get("odds_away")
        })
        sel_map = {
            "home": ("Home", ph, row.get("odds_home")),
            "draw": ("Draw", pd, row.get("odds_draw")),
            "away": ("Away", pa, row.get("odds_away"))
        }

        vb_records = []
        for k, (label, mprob, odd) in sel_map.items():
            implied_prob = implied.get(k)
            if implied_prob is None or odd is None:
                continue
            ev = mprob - implied_prob
            if ev >= EV_THRESHOLD_HIGH:
                conf = "High"
            elif ev >= EV_THRESHOLD_MED:
                conf = "Medium"
            elif ev >= EV_THRESHOLD_LOW:
                conf = "Low"
            else:
                conf = None
            if conf:
                stake = float(kelly_fraction(mprob, odd, f_min=0.01, f_max=0.1))
                vb = {
                    "match_id": int(mid),
                    "market": "1X2",
                    "selection": label,
                    "odds": float(odd),
                    "implied": float(implied_prob),
                    "model_prob": float(mprob),
                    "ev": float(ev),
                    "stake": stake,
                    "confidence": conf,
                    "round_number": row.get("round_number"),
                    "created_at": datetime.utcnow().isoformat()
                }
                vb_records.append(vb)

        if dry_run:
            preds_export.append({
                **pred_record,
                "home_team": row.get("home_team"),
                "away_team": row.get("away_team"),
                "round_number": row.get("round_number")
            })
            for vb in vb_records:
                vbets_export.append({**vb, "home_team": row.get("home_team"), "away_team": row.get("away_team")})
        else:
            pr = Prediction(
                match_id=int(mid), market="1X2", model_version=model_name,
                prob_home=ph, prob_draw=pd, prob_away=pa, confidence="Medium"
            )
            sess.add(pr)
            sess.commit()
            created_preds += 1
            for vb in vb_records:
                v = ValueBet(
                    match_id=vb["match_id"], market=vb["market"],
                    selection=vb["selection"], odds=vb["odds"],
                    implied=vb["implied"], model_prob=vb["model_prob"],
                    ev=vb["ev"], stake=vb["stake"], result="pending",
                    round_number=vb["round_number"]
                )
                sess.add(v)
                sess.commit()
                created_vbets += 1

    # --- patched dry-run CSV export ---
    if dry_run and out_dir:
        # Re-bind pandas to ensure pd wasn't shadowed earlier
        import importlib
        pd = importlib.import_module("pandas")

        out_dir.mkdir(parents=True, exist_ok=True)

        preds_cols = ["match_id", "model_version", "prob_home", "prob_draw", "prob_away",
                      "created_at", "home_team", "away_team", "round_number"]
        vb_cols = ["match_id", "market", "selection", "odds", "implied", "model_prob",
                   "ev", "stake", "confidence", "round_number", "created_at",
                   "home_team", "away_team"]

        try:
            if preds_export:
                preds_df = pd.DataFrame(preds_export)
            else:
                preds_df = pd.DataFrame(columns=preds_cols)
            for c in preds_cols:
                if c not in preds_df.columns:
                    preds_df[c] = pd.NA
            preds_df = preds_df[preds_cols]
        except Exception:
            preds_df = pd.DataFrame(columns=preds_cols)

        try:
            if vbets_export:
                vb_df = pd.DataFrame(vbets_export)
            else:
                vb_df = pd.DataFrame(columns=vb_cols)
            for c in vb_cols:
                if c not in vb_df.columns:
                    vb_df[c] = pd.NA
            vb_df = vb_df[vb_cols]
        except Exception:
            vb_df = pd.DataFrame(columns=vb_cols)

        preds_csv = out_dir / f"predictions_dryrun_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.csv"
        vb_csv = out_dir / f"valuebets_dryrun_{datetime.utcnow().strftime('%Y%m%d%H%M%S')}.csv"
        preds_df.to_csv(preds_csv, index=False)
        vb_df.to_csv(vb_csv, index=False)
        return len(preds_export), len(vbets_export), str(preds_csv), str(vb_csv)

    return created_preds, created_vbets, None, None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, help="Round number to predict (optional). If omitted, predict all future matches with result NULL.")
    parser.add_argument("--dry-run", action="store_true", help="Dry run: do not write to DB, export CSVs to out-dir.")
    parser.add_argument("--out-dir", default="reports/predictions", help="Directory for dry-run CSV outputs.")
    args = parser.parse_args()

    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        sess = db.session
        lgb_models, poisson_params, calibrator = load_models()
        mv = sess.query(ModelVersion).filter_by(market="1X2").order_by(ModelVersion.created_at.desc()).first()
        model_name = mv.name if mv else "lgb_1x2_unknown"

        if args.round:
            rows = sess.execute(
                text("SELECT id, home_team, away_team, odds_home, odds_draw, odds_away, round_number FROM matches WHERE round_number=:r AND result IS NULL"),
                {"r": args.round}
            ).fetchall()
        else:
            rows = sess.execute(
                text("SELECT id, home_team, away_team, odds_home, odds_draw, odds_away, round_number FROM matches WHERE result IS NULL")
            ).fetchall()

        if not rows:
            print("No upcoming matches found.")
            return

        match_rows = pd.DataFrame(
            [dict(r._mapping) if hasattr(r, "_mapping") else dict(r) for r in rows]
        ).set_index('id')

        out_dir = Path(args.out_dir)
        created_preds, created_vbets, preds_csv, vb_csv = compute_and_store(
            match_rows, lgb_models, poisson_params, calibrator,
            sess, model_name, dry_run=args.dry_run, out_dir=out_dir
        )

        if args.dry_run:
            sess.add(EventLog(
                level="INFO",
                message="Batch predictions dry-run",
                meta=json.dumps({
                    "preds": created_preds,
                    "vbets": created_vbets,
                    "preds_csv": preds_csv,
                    "vb_csv": vb_csv
                })[:2000]
            ))
            sess.commit()
            print("Dry-run complete.", {"predictions": created_preds, "value_bets": created_vbets,
                                        "preds_csv": preds_csv, "vb_csv": vb_csv})
        else:
            sess.add(EventLog(
                level="INFO",
                message="Batch predictions generated",
                meta=json.dumps({"preds": created_preds, "vbets": created_vbets})[:2000]
            ))
            sess.commit()
            print("Done.", {"predictions": created_preds, "value_bets": created_vbets})
    finally:
        ctx.pop()


if __name__ == "__main__":
    main()
