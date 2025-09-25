# app/utils/odds.py
"""
Odds helpers: implied probability, overround normalization, simple Kelly stake.
"""
from typing import Dict, Tuple
import math

def implied_prob(odds: float) -> float:
    if odds is None or odds <= 0:
        return None
    return 1.0 / float(odds)

def normalize_implied_probs(odds_triplet: Dict[str, float]) -> Dict[str, float]:
    """
    odds_triplet: {"home": float, "draw": float, "away": float}
    Returns normalized implied probs summing to 1.0 accounting for overround.
    """
    ips = {}
    for k in ("home","draw","away"):
        o = odds_triplet.get(k)
        ips[k] = None if o in (None,0) else 1.0 / o
    vals = [v for v in ips.values() if v is not None]
    s = sum(vals) if vals else None
    if not s:
        return {"home": None, "draw": None, "away": None}
    return {k: (ips[k] / s if ips[k] is not None else None) for k in ips}

def kelly_fraction(p: float, odds: float, f_min: float = 0.0, f_max: float = 1.0) -> float:
    """
    Simple fractional Kelly: f = (bp - q) / b where b = odds-1, q = 1-p.
    Returns fraction of bankroll to stake (clipped between f_min and f_max).
    If invalid inputs, returns 0.0.
    """
    if p is None or odds is None or odds <= 1.0:
        return 0.0
    b = odds - 1.0
    q = 1.0 - p
    f = (b * p - q) / b
    if math.isnan(f):
        return 0.0
    return max(f_min, min(f_max, f))
