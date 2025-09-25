import sqlite3, json
conn = sqlite3.connect("data/sokakik.db")
cur = conn.cursor()
for row in cur.execute("SELECT id, meta_json, created_at, started_at FROM job_runs WHERE id IN (24,26,27,28,29)"):
    jid, meta_raw, created_at, started_at = row
    try:
        m = json.loads(meta_raw) if isinstance(meta_raw, str) else meta_raw
    except Exception:
        m = meta_raw
    print("id:", jid, "round:", m.get("round"), "started_at:", started_at, "created_at:", created_at)
conn.close()
