# scripts/normalize_job_runs.py
import sqlite3
import json
from pathlib import Path

DB = Path("data") / "sokakik.db"
TARGET_IDS = None  # set to [24,26,27] to limit, or None to normalize all rows

def normalize_meta(m):
    changed = False
    if isinstance(m, dict):
        r = m.get("round")
        if isinstance(r, bool):
            m["round"] = int(r)
            changed = True
    return m, changed

def main():
    conn = sqlite3.connect(str(DB))
    cur = conn.cursor()
    q = "SELECT id, meta_json, created_at, started_at FROM job_runs"
    if TARGET_IDS:
        q += " WHERE id IN ({})".format(",".join(str(x) for x in TARGET_IDS))
    rows = list(cur.execute(q))
    for jid, meta_raw, created_at, started_at in rows:
        # parse meta_json
        meta = None
        parsed = False
        try:
            if isinstance(meta_raw, str):
                meta = json.loads(meta_raw)
            else:
                meta = meta_raw
            parsed = True
        except Exception:
            meta = meta_raw

        updated = False
        if parsed and isinstance(meta, dict):
            meta, changed = normalize_meta(meta)
            if changed:
                cur.execute("UPDATE job_runs SET meta_json = ? WHERE id = ?", (json.dumps(meta), jid))
                updated = True

        # set started_at if missing and created_at present
        if (not started_at) and created_at:
            cur.execute("UPDATE job_runs SET started_at = ? WHERE id = ?", (created_at, jid))
            updated = True

        if updated:
            print(f"patched job {jid}")

    conn.commit()
    conn.close()
    print("normalize complete")

if __name__ == "__main__":
    main()
