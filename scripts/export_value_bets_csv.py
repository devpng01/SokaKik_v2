# scripts/export_value_bets_csv.py
import sqlite3, csv
from pathlib import Path
DB = Path("data") / "sokakik.db"
OUT = Path("value_bets_review.csv")
conn = sqlite3.connect(str(DB)); conn.row_factory = sqlite3.Row
cur = conn.cursor()
cur.execute("""
SELECT vb.id, vb.match_id, m.home_team, m.away_team, m.scheduled_utc, vb.market, vb.selection, vb.odds, vb.implied, vb.model_prob, vb.ev, vb.stake, vb.result
FROM value_bets vb
JOIN matches m ON vb.match_id = m.id
ORDER BY vb.created_at DESC
""")
rows = cur.fetchall()
with open(OUT, "w", newline="", encoding="utf-8") as fh:
    w = csv.writer(fh)
    w.writerow(["id","match_id","home","away","scheduled_utc","market","selection","odds","implied","model_prob","ev","stake","result"])
    for r in rows:
        w.writerow([r['id'], r['match_id'], r['home_team'], r['away_team'], r['scheduled_utc'], r['market'], r['selection'], r['odds'], r['implied'], r['model_prob'], r['ev'], r['stake'], r['result']])
print("Wrote", OUT)
conn.close()
