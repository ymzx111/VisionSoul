"""只读查证 backend/storage/test/p174/chat.sqlite3 中历史三道真题（记录22、23、24及P180记录45、46）。"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "backend" / "storage" / "test" / "p174" / "chat.sqlite3"
OUT_DIR = Path(__file__).resolve().parent / "results"


def main() -> None:
    OUT_DIR.mkdir(exist_ok=True)
    if not DB_PATH.exists():
        print(f"DB not found: {DB_PATH}")
        return
    # 以只读 URI 模式打开，确保绝对不写入
    conn = sqlite3.connect(f"file:{DB_PATH.as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    tables = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
    report = {"db_path": str(DB_PATH), "tables": tables, "records": {}}

    # 查找包含 22, 23, 24, 45, 46 的记录表（通常是 fill_attempts 或 messages 或类似表）
    for tbl in tables:
        cols = [r[1] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()]
        if "id" in cols:
            rows = cur.execute(f"SELECT * FROM {tbl} WHERE id IN (22, 23, 24, 38, 39, 40, 41, 42, 45, 46)").fetchall()
            if rows:
                report["records"][tbl] = []
                for row in rows:
                    d = dict(row)
                    # 截断超长字段以便阅读，同时保留关键摘要
                    trimmed = {}
                    for k, v in d.items():
                        if isinstance(v, str) and len(v) > 800:
                            trimmed[k] = v[:800] + f"... [len={len(v)}]"
                        else:
                            trimmed[k] = v
                    report["records"][tbl].append(trimmed)

    conn.close()
    out_file = OUT_DIR / "history_p177_p180_evidence.json"
    out_file.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved read-only evidence to {out_file}")
    for tbl, recs in report["records"].items():
        print(f"  Table {tbl}: found {len(recs)} target records (ids={[r.get('id') for r in recs]})")


if __name__ == "__main__":
    main()
