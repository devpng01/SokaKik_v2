# scripts/inspect_all.py
"""
Print predictions, value bets, and event logs in sequence.
Usage:
  python .\scripts\inspect_all.py
"""
import sqlite3, json, sys
from pathlib import Path

DB = Path("data") / "sokakik.db"
if not DB.exists():
    print("Database not found:", DB); sys.exit(1)

conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
cur = conn.cursor()

def print_section(title, query):
    print("\n" + "="*40)
    print(title)
    print("="*40)
    cur.execute(query)
    rows = cur.fetchall()
    if not rows:
        print("None")
    for r in rows:
        print(json.dumps(dict(r), default=str))

print_section("Latest predictions (10)", """
SELECT p.id, p.match_id, p.market, p.prob_home, p.prob_draw, p.prob_away, p.model_version, p.created_at,
       m.home_team, m.away_team, m.round_number
FROM predictions p
JOIN matches m ON p.match_id = m.id
ORDER BY p.created_at DESC
LIMIT 10
""")

print_section("Recent value bets (20)", """
SELECT vb.id, vb.match_id, vb.market, vb.selection, vb.odds, vb.implied, vb.model_prob, vb.ev, vb.stake, vb.result, vb.created_at,
       m.home_team, m.away_team, m.round_number
FROM value_bets vb
JOIN matches m ON vb.match_id = m.id
ORDER BY vb.created_at DESC
LIMIT 20
""")

print_section("Recent event logs (20)", "SELECT id, level, message, meta, created_at FROM event_logs ORDER BY id DESC LIMIT 20")

conn.close()
