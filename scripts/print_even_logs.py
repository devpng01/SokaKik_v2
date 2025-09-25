# scripts/print_event_logs.py
import sqlite3, json
from pathlib import Path

DB = Path("data") / "sokakik.db"
conn = sqlite3.connect(str(DB))
conn.row_factory = sqlite3.Row
for r in conn.execute("SELECT id, level, message, meta, created_at FROM event_logs ORDER BY id DESC LIMIT 20"):
    row = dict(r)
    try:
        if row.get("meta"):
            row["meta"] = json.loads(row["meta"])
    except Exception:
        pass
    print(row)
conn.close()
