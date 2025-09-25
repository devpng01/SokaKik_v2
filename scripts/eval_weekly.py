# scripts/eval_weekly.py
"""
Resolve ValueBets after results are in, compute P/L and accuracy per round & season.

Run:
    python .\scripts\eval_weekly.py --round 10

Behavior:
 - For all ValueBet rows with result='pending' and match result available, mark win/lose/push and compute profit
 - Compute per-round summary: bets, wins, losses, win_rate, total_profit
 - Compute season cumulative metrics and write EventLog entry with summary
"""
import argparse
from pathlib import Path
import json
from datetime import datetime
import sqlite3

# ensure project imports
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app, db
from app.models import ValueBet, Match, EventLog

def resolve_bets(session, round_number=None):
    q = session.query(ValueBet).filter(ValueBet.result == "pending")
    if round_number is not None:
        q = q.filter(ValueBet.round_number == round_number)
    pending = q.all()
    resolved = 0; wins = 0; losses = 0; pushes = 0; total_profit = 0.0
    for vb in pending:
        m = session.query(Match).filter_by(id=vb.match_id).first()
        if not m or m.result is None:
            continue
        # determine if selection won
        won = False; push = False
        sel = vb.selection.lower()
        if vb.market == "1X2":
            if sel == "home" and m.result == "H": won = True
            elif sel == "away" and m.result == "A": won = True
            elif sel == "draw" and m.result == "D": won = True
        # handle push scenarios (rare for 1X2)
        if won:
            profit = (vb.odds - 1.0) * (vb.stake or 1.0)
            vb.result = "win"
            vb.profit = profit
            wins += 1
            total_profit += profit
        else:
            vb.result = "lose"
            vb.profit = -(vb.stake or 1.0)
            losses += 1
            total_profit -= (vb.stake or 1.0)
        vb.resolved_at = datetime.utcnow()
        session.add(vb)
        resolved += 1
    session.commit()
    return {"resolved":resolved,"wins":wins,"losses":losses,"pushes":pushes,"profit":total_profit}

def summarize_round(session, round_number):
    # compute stats for round
    q = session.query(ValueBet).filter(ValueBet.round_number == round_number)
    bets = q.count()
    wins = q.filter(ValueBet.result == "win").count()
    losses = q.filter(ValueBet.result == "lose").count()
    profit = session.query(db.func.sum(ValueBet.profit)).filter(ValueBet.round_number == round_number).scalar() or 0.0
    win_rate = (wins / bets) if bets>0 else None
    return {"round":round_number,"bets":bets,"wins":wins,"losses":losses,"profit":float(profit),"win_rate":win_rate}

def summarize_season(session, season):
    # compute all bets in season (requires join with matches)
    rows = session.execute("""
        SELECT vb.id, vb.profit, m.season FROM value_bets vb
        JOIN matches m ON vb.match_id = m.id
        WHERE m.season = :season
    """, {"season":season}).fetchall()
    bets = len(rows)
    profit = sum([r[1] or 0.0 for r in rows])
    wins = session.query(ValueBet).join(Match, ValueBet.match_id == Match.id).filter(Match.season==season, ValueBet.result=="win").count()
    losses = session.query(ValueBet).join(Match, ValueBet.match_id == Match.id).filter(Match.season==season, ValueBet.result=="lose").count()
    win_rate = (wins / bets) if bets>0 else None
    return {"season":season,"bets":bets,"wins":wins,"losses":losses,"profit":float(profit),"win_rate":win_rate}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", type=int, help="Round number to resolve (optional)")
    parser.add_argument("--season", type=str, help="Season to summarize (optional)")
    args = parser.parse_args()
    app = create_app(); ctx = app.app_context(); ctx.push()
    try:
        sess = db.session
        res = resolve_bets(sess, round_number=args.round)
        summary = {"resolved":res}
        if args.round:
            rsum = summarize_round(sess, args.round)
            summary['round_summary'] = rsum
        if args.season:
            ssum = summarize_season(sess, args.season)
            summary['season_summary'] = ssum
        sess.add(EventLog(level="INFO", message="Weekly evaluation run", meta=json.dumps(summary)))
        sess.commit()
        print("Evaluation complete:", summary)
    finally:
        ctx.pop()

if __name__ == "__main__":
    main()
