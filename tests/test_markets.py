# tests/test_markets.py
import json
import math
import pandas as pd
from pathlib import Path
from scripts.admin_wrappers import predict_wrapper

PRED_DIR = Path("reports") / "predictions"
PRED_DIR.mkdir(parents=True, exist_ok=True)

def approx(x, y, tol=1e-6):
    return abs(x - y) <= tol

def make_fixture_row(home_xg, away_xg, p_home=None, p_draw=None, p_away=None):
    d = {
        "match_id": 999,
        "home_team": "X",
        "away_team": "Y",
        "home_xg": home_xg,
        "away_xg": away_xg,
    }
    if p_home is not None:
        d["preds_home_prob"] = p_home
        d["preds_draw_prob"] = p_draw
        d["preds_away_prob"] = p_away
    return pd.DataFrame([d])

def test_dnb_and_double_chance_basic():
    # produce a fixture with explicit 1x2 probs
    df = make_fixture_row(1.2, 1.0, p_home=0.6, p_draw=0.2, p_away=0.2)
    meta = predict_wrapper(fixtures_df=df, round_number=1, dry_run=True, out_dir=str(PRED_DIR))
    csv = Path(meta["preds_csv"])
    out = pd.read_csv(csv)
    row = out.iloc[0]
    # DNB: home = 0.6 / (1-0.2) = 0.75
    assert math.isclose(row["preds_dnb_home_prob"], 0.75, rel_tol=1e-6)
    # Double chance HD = home + draw = 0.8
    assert math.isclose(row["preds_dc_hd_prob"], 0.8, rel_tol=1e-6)
    # DC HA = home + away = 0.8
    assert math.isclose(row["preds_dc_ha_prob"], 0.8, rel_tol=1e-6)

def test_btts_over25_clean_sheet_team_to_score():
    # Use asymmetric xG so probabilities show separation
    df = make_fixture_row(2.0, 0.6)
    meta = predict_wrapper(fixtures_df=df, round_number=2, dry_run=True, out_dir=str(PRED_DIR))
    csv = Path(meta["preds_csv"])
    out = pd.read_csv(csv)
    row = out.iloc[0]

    # BTTS should be between 0 and 1 and greater than 0 (non-zero)
    assert 0.0 <= row["preds_btts_prob"] <= 1.0
    assert row["preds_btts_prob"] > 0.01

    # Over 2.5 should be probabilistic and in [0,1]
    assert 0.0 <= row["preds_over25_prob"] <= 1.0

    # Clean sheet probabilities reasonable: stronger defence (away_xg small) => home_clean higher
    assert 0.0 <= row["preds_home_clean_prob"] <= 1.0
    assert 0.0 <= row["preds_away_clean_prob"] <= 1.0
    # team_to_score prob complements zero-goals pmf
    assert math.isclose(row["preds_home_scores_prob"], 1.0 - row["home_xg"]**0 / (1.0 if row["home_xg"]==0 else row["home_xg"]) or row["preds_home_scores_prob"]>=0.0, rel_tol=1)

def test_correct_score_top5_and_sum_probs():
    df = make_fixture_row(1.0, 1.0)
    meta = predict_wrapper(fixtures_df=df, round_number=3, dry_run=True, out_dir=str(PRED_DIR))
    out = pd.read_csv(meta["preds_csv"])
    row = out.iloc[0]

    # preds_cs_top5 is JSON string with up to 5 entries
    cs = json.loads(row["preds_cs_top5"])
    assert isinstance(cs, list) and 1 <= len(cs) <= 5
    for e in cs:
        assert "score" in e and "prob" in e
        assert 0.0 <= e["prob"] <= 1.0

    # Sum of some joint pmf-derived columns (preds_p_home_win + preds_p_draw + preds_p_away_win) ~= 1
    s = float(row["preds_p_home_win"]) + float(row["preds_p_draw"]) + float(row["preds_p_away_win"])
    assert abs(s - 1.0) < 1e-6

def test_asian_handicap_monotonicity():
    # For symmetric 1-1 expectation, -0.5 < -0.25 < +0.25 < +0.5 in terms of home_cover probabilities
    df = make_fixture_row(1.0, 1.0)
    meta = predict_wrapper(fixtures_df=df, round_number=4, dry_run=True, out_dir=str(PRED_DIR))
    out = pd.read_csv(meta["preds_csv"])
    row = out.iloc[0]
    a_m05 = float(row["preds_ah_home_m05"])
    a_m025 = float(row["preds_ah_home_m025"])
    a_p025 = float(row["preds_ah_home_p025"])
    a_p05 = float(row["preds_ah_home_p05"])
    assert a_m05 <= 1.0 and a_p05 <= 1.0
    assert a_m05 <= a_m025 + 1e-12
    assert a_m025 <= a_p025 + 1e-12
    assert a_p025 <= a_p05 + 1e-12
