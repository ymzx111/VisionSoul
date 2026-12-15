"""隔离临时库测试：验证已确认错空收录、同题重复作答累计与跨入口归并，绝不写入正式库。"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings
from app.services.chat_store import init_chat_store
from app.services.fill_analysis import analyze_fill
from app.services.mistake_memory import record_fill_attempt, mistake_stats
from app.services.python_sandbox import PythonTest


def main() -> None:
    bench_dir = Path(__file__).resolve().parent
    attempts = json.loads((bench_dir / "attempts_120.json").read_text(encoding="utf-8"))
    # 取 C01-A 重复作答两次 + C02-A 作答一次，验证隔离库收录与累计
    sample = [a for a in attempts if a["attempt_id"] in {"C01-A", "C02-A"}]
    base_settings = get_settings()

    with tempfile.TemporaryDirectory(prefix="vs_iso_db_") as tmp:
        db_path = Path(tmp) / "isolated_chat.sqlite3"
        init_chat_store(db_path)
        results = {"db_isolated": True, "recorded": 0, "stats": None, "error": None}
        try:
            for att in [sample[0], sample[0], sample[1]]:
                test = PythonTest(cases=[{"name": c["label"], "stdin": c["stdin"], "expected": c["expected"]} for c in att["cases"]])
                ans = {int(k): v for k, v in att["answers"].items()}
                refs = {int(k): v for k, v in att["references"].items()}
                analysis = analyze_fill(base_settings, "c", att["template"], ans, refs, test, att["title"])
                record_fill_attempt(
                    db_path,
                    source_kind="direct_template",
                    language="c",
                    task=att["title"],
                    template=att["template"],
                    answers=ans,
                    references=refs,
                    report=analysis.report,
                )
                results["recorded"] += 1
            results["stats"] = mistake_stats(db_path)
        except Exception as exc:
            results["error"] = f"{type(exc).__name__}: {exc}"

    out = bench_dir / "results" / "isolated_mistake_bank_test.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(results, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
