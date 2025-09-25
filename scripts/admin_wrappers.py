# scripts/admin_wrappers.py
from pathlib import Path
from datetime import datetime
import json
import numpy as np
import pandas as pd
from math import exp, factorial
import tempfile
import shutil

PREDICTIONS_DIR = Path("reports") / "predictions"
PREDICTIONS_DIR.mkdir(parents=True, exist_ok=True)


def _poisson_pmf(k, lam):
    # safe poisson pmf
    if lam < 0:
        lam = 0.0
    try:
        return (lam**k) * exp(-lam) / factorial(k)
    except OverflowError:
        return 0.0


def _pmf_list(lam, max_goals=6):
    # returns list of pmf for 0..max_goals and a tail mass for >max_goals
    pmfs = [_poisson_pmf(k, lam) for k in range(0, max_goals + 1)]
    tail = max(0.0, 1.0 - sum(pmfs))
    pmfs.append(tail)  # index max_goals+1 is tail
    return pmfs  # length max_goals+2


def _joint_pmf(home_pmf, away_pmf, max_goals=6):
    # compute joint pmf matrix up to max_goals each; tail mass is distributed to combos with tail
    H = len(home_pmf) - 1
    A = len(away_pmf) - 1
    joint = {}
    for i in range(0, H + 1):
        for j in range(0, A + 1):
            prob = home_pmf[i] * away_pmf[j]
            joint[(i, j)] = prob
    # approximate joint mass for tails (if either side in tail index)
    tail_H = home_pmf[-1]
    tail_A = away_pmf[-1]
    # Add tail interactions into cells
    joint[(H, A)] += tail_H * tail_A
    for i in range(0, H):
        joint[(i, A)] += home_pmf[i] * tail_A
    for j in range(0, A):
        joint[(H, j)] += tail_H * away_pmf[j]

    # Normalize to ensure total probability sums to 1.0 (guards against tiny float drift)
    total = sum(joint.values())
    if total > 0:
        for k in list(joint.keys()):
            joint[k] = joint[k] / total

    return joint


def _top_n_scores_from_joint(joint, n=5):
    # joint is dict[(h,a)] -> prob
    items = sorted(joint.items(), key=lambda kv: kv[1], reverse=True)
    top = items[:n]
    return [{"score": f"{h}-{a}", "prob": float(p)} for (h, a), p in top]


def _clip_prob(x):
    if np.isnan(x) or x is None:
        return 0.0
    return float(min(max(x, 0.0), 1.0))


def _write_preds_csv(df_preds, out_dir=None, prefix="predictions"):
    project_root = Path(__file__).resolve().parents[1]
    out_root = Path(out_dir) if out_dir else project_root.joinpath("reports", "predictions")
    out_root.mkdir(parents=True, exist_ok=True)

    ts = datetime.utcnow().strftime("%Y%m%d%H%M%S")
    fname = f"{prefix}_{ts}.csv"
    dest = out_root.joinpath(fname)

    # atomic write: write to temp file then move
    with tempfile.NamedTemporaryFile(mode="w", delete=False, newline="", encoding="utf-8") as tf:
        temp_path = Path(tf.name)
        df_preds.to_csv(tf, index=False)
    shutil.move(str(temp_path), str(dest))
    return dest.resolve().as_posix()


def predict_wrapper(fixtures_df=None, round_number=None, dry_run=False, out_dir=None,
                    default_home_xg=1.2, default_away_xg=1.0, max_goals=6):
    """
    Predict markets for a batch of fixtures.
    """

    # --- normalize fixtures_df input ---
    if fixtures_df is None:
        fixtures_df = None
    elif isinstance(fixtures_df, pd.DataFrame):
        fixtures_df = fixtures_df.copy()
    elif isinstance(fixtures_df, list):
        try:
            fixtures_df = pd.DataFrame(fixtures_df)
        except Exception:
            fixtures_df = None
    elif isinstance(fixtures_df, dict):
        try:
            fixtures_df = pd.DataFrame([fixtures_df])
        except Exception:
            fixtures_df = None
    else:
        fixtures_df = None

    # --- prepare input fixtures DataFrame (placeholder if None) ---
    if fixtures_df is None:
        fixtures_df = pd.DataFrame({
            "match_id": [1, 2, 3],
            "home_team": ["A", "B", "C"],
            "away_team": ["D", "E", "F"],
            "preds_home_prob": [0.55, 0.35, 0.48],
            "preds_draw_prob": [0.20, 0.30, 0.30],
            "preds_away_prob": [0.25, 0.35, 0.22],
            "home_xg": [default_home_xg, default_home_xg, default_home_xg],
            "away_xg": [default_away_xg, default_away_xg, default_away_xg],
        })

    # Ensure base probability columns exist
    if "preds_home_prob" not in fixtures_df:
        h = fixtures_df.get("home_xg", pd.Series(default_home_xg, index=fixtures_df.index)).astype(float)
        a = fixtures_df.get("away_xg", pd.Series(default_away_xg, index=fixtures_df.index)).astype(float)
        adv = (h - a)
        exp_h = np.exp(adv)
        exp_d = np.exp(-0.5)
        exp_a = np.exp(-adv)
        s = exp_h + exp_d + exp_a
        fixtures_df["preds_home_prob"] = exp_h / s
        fixtures_df["preds_draw_prob"] = exp_d / s
        fixtures_df["preds_away_prob"] = exp_a / s

    # Clip base probs and normalize
    for c in ("preds_home_prob", "preds_draw_prob", "preds_away_prob"):
        if c not in fixtures_df:
            fixtures_df[c] = 0.0
        fixtures_df[c] = pd.to_numeric(fixtures_df[c], errors="coerce").fillna(0.0).clip(0.0, 1.0)

    sum_probs = fixtures_df["preds_home_prob"] + fixtures_df["preds_draw_prob"] + fixtures_df["preds_away_prob"]
    sum_probs = sum_probs.replace(0.0, 1.0)
    fixtures_df["preds_home_prob"] = fixtures_df["preds_home_prob"] / sum_probs
    fixtures_df["preds_draw_prob"] = fixtures_df["preds_draw_prob"] / sum_probs
    fixtures_df["preds_away_prob"] = fixtures_df["preds_away_prob"] / sum_probs

    # --- Derive DNB ---
    denom = (1.0 - fixtures_df["preds_draw_prob"]).replace({0.0: np.nan})
    fixtures_df["preds_dnb_home_prob"] = fixtures_df["preds_home_prob"] / denom
    fixtures_df["preds_dnb_away_prob"] = fixtures_df["preds_away_prob"] / denom

    # --- Derive Double Chance ---
    fixtures_df["preds_dc_hd_prob"] = fixtures_df["preds_home_prob"] + fixtures_df["preds_draw_prob"]
    fixtures_df["preds_dc_ha_prob"] = fixtures_df["preds_home_prob"] + fixtures_df["preds_away_prob"]
    fixtures_df["preds_dc_da_prob"] = fixtures_df["preds_draw_prob"] + fixtures_df["preds_away_prob"]

    # --- Poisson PMFs ---
    if "home_xg" not in fixtures_df or "away_xg" not in fixtures_df:
        fixtures_df["home_xg"] = default_home_xg
        fixtures_df["away_xg"] = default_away_xg
    else:
        fixtures_df["home_xg"] = pd.to_numeric(fixtures_df["home_xg"], errors="coerce").fillna(default_home_xg)
        fixtures_df["away_xg"] = pd.to_numeric(fixtures_df["away_xg"], errors="coerce").fillna(default_away_xg)

    # --- compute fixture-level outputs ---
    out_rows = []
    for _, row in fixtures_df.iterrows():
        home_g_exp = float(row["home_xg"])
        away_g_exp = float(row["away_xg"])

        h_pmf = _pmf_list(home_g_exp, max_goals=max_goals)
        a_pmf = _pmf_list(away_g_exp, max_goals=max_goals)

        p_btts = 1.0 - (h_pmf[0] * a_pmf[0])
        joint = _joint_pmf(h_pmf, a_pmf, max_goals=max_goals)
        p_over25 = sum(p for (h, a), p in joint.items() if (h + a) >= 3)

        p_home_clean = a_pmf[0]
        p_away_clean = h_pmf[0]
        p_home_scores = 1.0 - h_pmf[0]
        p_away_scores = 1.0 - a_pmf[0]

        top5 = _top_n_scores_from_joint(joint, n=5)
        preds_cs_top5 = json.dumps(top5, ensure_ascii=False)

        p_home_win = sum(p for (h, a), p in joint.items() if h > a)
        p_draw = sum(p for (h, a), p in joint.items() if h == a)
        p_away_win = sum(p for (h, a), p in joint.items() if h < a)

        probs = {
            "preds_btts_prob": _clip_prob(p_btts),
            "preds_over25_prob": _clip_prob(p_over25),
            "preds_home_clean_prob": _clip_prob(p_home_clean),
            "preds_away_clean_prob": _clip_prob(p_away_clean),
            "preds_home_scores_prob": _clip_prob(p_home_scores),
            "preds_away_scores_prob": _clip_prob(p_away_scores),
            "preds_cs_top5": preds_cs_top5,
            "preds_p_home_win": _clip_prob(p_home_win),
            "preds_p_draw": _clip_prob(p_draw),
            "preds_p_away_win": _clip_prob(p_away_win),
        }

        out_row = {
            "match_id": row.get("match_id"),
            "home_team": row.get("home_team"),
            "away_team": row.get("away_team"),
            "preds_home_prob": _clip_prob(row.get("preds_home_prob", 0.0)),
            "preds_draw_prob": _clip_prob(row.get("preds_draw_prob", 0.0)),
            "preds_away_prob": _clip_prob(row.get("preds_away_prob", 0.0)),
            **probs,
            "home_xg": home_g_exp,
            "away_xg": away_g_exp,
        }
        out_rows.append(out_row)

    out_df = pd.DataFrame(out_rows)

    # Atomic CSV write
    prefix = "predictions_dryrun" if dry_run else "predictions"
    preds_csv_path = _write_preds_csv(out_df, out_dir=out_dir, prefix=prefix)

    meta = {
        "round": round_number,
        "dry_run": bool(dry_run),
        "markets": [
            "1x2", "dnb", "double_chance", "btts", "over25",
            "clean_sheet", "team_to_score", "correct_score", "asian_handicap"
        ],
        "preds_csv": preds_csv_path,
        "generated_at": datetime.utcnow().isoformat() + "Z",
        "rows": int(len(out_df))
    }

    return meta
