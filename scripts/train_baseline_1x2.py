# scripts/train_baseline_1x2.py
"""
Train baseline 1X2 models:
 - Poisson goal-rate estimator (per-team attack/defense lambdas)
 - LightGBM multiclass classifier
 - Logistic stacking calibrator that combines Poisson probs + LGBM probs + odds features

Outputs:
 - models/lgb_1x2.pkl (list of boosters or single booster)
 - models/poisson_params.json (team attack/defense/lambda)
 - models/calibrator.pkl (sklearn LogisticRegression)
 - models/feature_means_1x2.json (means for stacked feature imputation at prediction)
 - DB ModelVersion entry created

Run:
    python .\scripts\train_baseline_1x2.py --seasons 2020-2021 2021-2022 2022-2023
"""
import argparse
import json
from pathlib import Path
from datetime import datetime
import joblib
import numpy as np
import pandas as pd
from sklearn.model_selection import TimeSeriesSplit
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import log_loss, accuracy_score
import lightgbm as lgb

# ensure project imports
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import ModelVersion, EventLog
from scripts.feature_engineering import build_feature_matrix

MODEL_DIR = Path("models")
MODEL_DIR.mkdir(exist_ok=True)


def fit_poisson_params(df_train):
    """
    Simple Poisson rate estimates by team (attack/defense).
    Returns dict: {team: {"attack": a, "defense": d}} and global home_adv multiplier.
    """
    teams = sorted(set(df_train['home_team']).union(df_train['away_team']))
    A = {t: 1.0 for t in teams}
    D = {t: 1.0 for t in teams}
    mu = df_train[['home_goals', 'away_goals']].values.mean()
    home_adv = df_train['home_goals'].mean() / (
        df_train['away_goals'].mean() if df_train['away_goals'].mean() > 0 else 1.0
    )

    for _ in range(4):
        atk_sum = {t: 0.0 for t in teams}
        atk_cnt = {t: 0 for t in teams}
        def_sum = {t: 0.0 for t in teams}
        def_cnt = {t: 0 for t in teams}
        for _, r in df_train.iterrows():
            h = r['home_team']
            a = r['away_team']
            gh = r['home_goals']
            ga = r['away_goals']
            exp_h = mu * A[h] * D[a] * home_adv
            exp_a = mu * A[a] * D[h]
            if exp_h > 0:
                atk_sum[h] += gh / exp_h
                atk_cnt[h] += 1
                def_sum[a] += gh / exp_h
                def_cnt[a] += 1
            if exp_a > 0:
                atk_sum[a] += ga / exp_a
                atk_cnt[a] += 1
                def_sum[h] += ga / exp_a
                def_cnt[h] += 1
        for t in teams:
            if atk_cnt[t]:
                A[t] = max(0.01, np.mean([atk_sum[t]]))
            if def_cnt[t]:
                D[t] = max(0.01, np.mean([def_sum[t]]))

    params = {"teams": {}, "mu": float(mu), "home_adv": float(home_adv)}
    for t in teams:
        params["teams"][t] = {"attack": float(A[t]), "defense": float(D[t])}
    return params


def poisson_probs_for_fixture(params, home, away, max_goals=6):
    mu = params['mu']
    home_adv = params['home_adv']
    Ah = params['teams'].get(home, {"attack": 1.0})['attack']
    Dh = params['teams'].get(home, {"defense": 1.0})['defense']
    Aa = params['teams'].get(away, {"attack": 1.0})['attack']
    Da = params['teams'].get(away, {"defense": 1.0})['defense']
    lambda_h = mu * Ah * Da * home_adv
    lambda_a = mu * Aa * Dh

    from math import exp, factorial

    def poisson_p(k, lam):
        return (lam ** k) * exp(-lam) / (factorial(k) if k >= 0 else 1)

    ph, pd, pa = 0.0, 0.0, 0.0
    for gh in range(0, max_goals + 1):
        for ga in range(0, max_goals + 1):
            p = poisson_p(gh, lambda_h) * poisson_p(ga, lambda_a)
            if gh > ga:
                ph += p
            elif gh == ga:
                pd += p
            else:
                pa += p
    s = ph + pd + pa
    if s <= 0:
        return {"ph": 0.33, "pd": 0.33, "pa": 0.34, "lambda_h": lambda_h, "lambda_a": lambda_a}
    return {"ph": ph / s, "pd": pd / s, "pa": pa / s, "lambda_h": lambda_h, "lambda_a": lambda_a}


def prepare_dataset(session, seasons):
    Xy = build_feature_matrix(session, seasons_include=seasons, lookbacks=(3, 5, 10))
    if Xy.empty:
        raise SystemExit("No features returned.")

    df = Xy.copy()
    df = df[~df['target_1x2'].isna()]

    feature_cols = [
        c for c in df.columns if any(p in c for p in ['gf_roll', 'ga_roll', 'pts_roll', 'xg_diff', 'implied_', 'days_rest'])
    ]
    X = df[feature_cols].fillna(0.0)
    y = df['target_1x2'].astype(int)
    meta = df[['league', 'season', 'round_number', 'home_team', 'away_team', 'scheduled_utc',
               'odds_home', 'odds_draw', 'odds_away']]
    return X, y, meta, df


def train_lgbm(X, y):
    params = {"objective": "multiclass", "num_class": 3, "metric": "multi_logloss", "verbosity": -1}
    lgb_train = lgb.Dataset(X, label=y)
    booster = lgb.train(params, lgb_train, num_boost_round=200)
    return booster


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seasons", nargs="+", help="seasons to include for training", required=True)
    parser.add_argument("--model-name", default=f"lgb_1x2_v{datetime.utcnow().strftime('%Y%m%d%H%M')}")
    args = parser.parse_args()

    app = create_app()
    ctx = app.app_context()
    ctx.push()
    try:
        sess = db.session
        X, y, meta, df_full = prepare_dataset(sess, args.seasons)

        # --- PATCH: Save feature column ordering ---
        FEATURE_COLS_FILE = MODEL_DIR / "feature_cols_1x2.json"
        feature_cols = list(X.columns)
        with open(FEATURE_COLS_FILE, "w", encoding="utf-8") as fh:
            json.dump(feature_cols, fh)
        print(f"Saved feature columns ({len(feature_cols)}) -> {FEATURE_COLS_FILE}")
        # ------------------------------------------

        times = pd.to_datetime(meta['scheduled_utc'])
        tscv = TimeSeriesSplit(n_splits=3)
        fold = 0
        lgb_models = []
        scores = []
        for train_idx, val_idx in tscv.split(X):
            fold += 1
            trX, vaX = X.iloc[train_idx], X.iloc[val_idx]
            trY, vaY = y.iloc[train_idx], y.iloc[val_idx]
            model = train_lgbm(trX, trY)
            preds = model.predict(vaX)
            val_loss = log_loss(vaY, preds)
            val_acc = accuracy_score(vaY, np.argmax(preds, axis=1))
            scores.append({"fold": fold, "logloss": float(val_loss), "accuracy": float(val_acc)})
            lgb_models.append(model)

        # fit Poisson on full dataset
        params = fit_poisson_params(df_full)

        # --- begin patch (robust stacking) ---
        preds_list = []
        for m in lgb_models:
            p = m.predict(X)  # LightGBM predict; expected (n_samples, n_classes)
            p = np.asarray(p)
            if p.ndim == 1:
                raise RuntimeError(
                    "LightGBM model.predict returned 1-D array. Expected probability matrix (n_samples, n_classes)."
                )
            if p.ndim == 2:
                preds_list.append(p)
            else:
                preds_list.append(p.reshape((p.shape[0], -1)))

        if not preds_list:
            raise RuntimeError("No LightGBM model predictions were produced.")

        lgb_probs = np.mean(np.stack(preds_list, axis=0), axis=0)

        poisson_rows = []
        for _, r in df_full.iterrows():
            ph = poisson_probs_for_fixture(params, r['home_team'], r['away_team'])
            poisson_rows.append([ph['ph'], ph['pd'], ph['pa']])
        poisson_arr = np.array(poisson_rows)
        if poisson_arr.ndim == 1:
            poisson_arr = poisson_arr.reshape(-1, 1)

        n = lgb_probs.shape[0]
        if poisson_arr.shape[0] != n:
            raise RuntimeError(
                f"Shape mismatch: lgb_probs rows={n} vs poisson_arr rows={poisson_arr.shape[0]}"
            )

        implied_cols = df_full[['implied_home_norm', 'implied_draw_norm', 'implied_away_norm']].fillna(0.0).values
        if implied_cols.shape[0] != n:
            raise RuntimeError(
                f"Shape mismatch: implied cols rows={implied_cols.shape[0]} vs expected {n}"
            )

        stack_X = np.hstack([lgb_probs, poisson_arr, implied_cols])
        # --- end patch ---

        stack_y = df_full['target_1x2'].astype(int).values

        calibrator = LogisticRegression(multi_class="multinomial", max_iter=200)
        calibrator.fit(stack_X, stack_y)

        stack_preds = calibrator.predict_proba(stack_X)
        overall_loss = log_loss(stack_y, stack_preds)
        overall_acc = accuracy_score(stack_y, np.argmax(stack_preds, axis=1))

        # --- begin insert: save stacked feature means for prediction-time imputation ---
        # build stacking matrix on full training set (same order used for calibrator)
        implied_cols = df_full[['implied_home_norm','implied_draw_norm','implied_away_norm']].fillna(0.0).values
        # ensure shapes match
        n_samples = lgb_probs.shape[0]
        if poisson_arr.shape[0] != n_samples:
            raise RuntimeError(f"Unexpected shape mismatch when computing stack means: lgb {n_samples} vs poisson {poisson_arr.shape[0]}")
        if implied_cols.shape[0] != n_samples:
            raise RuntimeError(f"Unexpected shape mismatch when computing stack means: lgb {n_samples} vs implied {implied_cols.shape[0]}")

        # order used during calibrator training: [lgb_prob_class0, class1, class2, poisson_ph, poisson_pd, poisson_pa, implied_home_norm, implied_draw_norm, implied_away_norm]
        stack_matrix = np.hstack([lgb_probs, poisson_arr, implied_cols])
        stack_means = np.nanmean(stack_matrix, axis=0).tolist()

        # persist means (list) for prediction-time imputation
        FEATURE_MEANS_FILE = MODEL_DIR / "feature_means_1x2.json"
        FEATURE_MEANS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(FEATURE_MEANS_FILE, "w", encoding="utf-8") as fh:
            json.dump(stack_means, fh)
        print(f"Saved stack feature means -> {FEATURE_MEANS_FILE}")
        # --- end insert ---

        joblib.dump(lgb_models, MODEL_DIR / "lgb_1x2.pkl")
        joblib.dump(params, MODEL_DIR / "poisson_params.json")
        joblib.dump(calibrator, MODEL_DIR / "calibrator_1x2.pkl")

        mv = ModelVersion(
            name=args.model_name,
            market="1X2",
            metadata_json=json.dumps({"scores": scores, "overall_loss": overall_loss, "overall_acc": overall_acc}),
        )
        sess.add(mv)
        sess.commit()
        mv_id = mv.id
        sess.add(
            EventLog(
                level="INFO",
                message="Trained 1X2 baseline",
                meta=json.dumps({"model": args.model_name, "mv_id": mv_id, "scores": scores})[:2000],
            )
        )
        sess.commit()
        print("Training complete.", {"scores": scores, "overall_loss": overall_loss, "overall_acc": overall_acc})
    finally:
        ctx.pop()


if __name__ == "__main__":
    main()
