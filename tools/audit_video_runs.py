"""Read-only video regression audit. Run with the ground truth and one run JSON per round."""
import json
import re
import sys
from pathlib import Path


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def audit(row, gt):
    local = (row.get("response") or {}).get("local_source") or {}
    ev = (local.get("fill_review_view") or {}).get("evidence") or {}
    blanks, runs = ev.get("blanks", []), ev.get("runs", [])
    expected = set(gt["expected_wrong_slots"])
    located = {b["id"] for b in blanks if b["classification"] == "located"}
    actual = (ev.get("source") or "").splitlines()
    marked = {}
    for line in gt["student_code"].splitlines():
        tag = re.search(r"(?:#|//)\s*填空题([①②③④⑤])", line)
        if tag:
            marked[ord(tag[1])-ord("①")+1] = line[:tag.start()].rstrip()
    # Exact marked lines auto-pass. Differences (even formatting) need review.
    matched = set()
    for b in blanks:
        n, i = b["id"], b.get("source_line") or 0
        if n in marked and 0 < i <= len(actual):
            line = actual[i-1].rstrip()
            target = marked[n]
            if gt["language"] == "c":
                line, target = line.lstrip(), target.lstrip()
            if line == target or (line.startswith(target) and line[len(target):].lstrip().startswith(("//", "#"))):
                matched.add(n)
    ids = set(gt["slot_ids"])
    review = sorted(ids - matched)
    ok = (row["http_status"] == 200 and sorted(b["id"] for b in blanks) == sorted(ids)
          and (ev.get("submission") or {}).get("language") == gt["language"]
          and bool(runs) and runs[0]["label"] == "原始作答"
          and (local.get("python_check") or {}).get("status") == "passed"
          and located == expected and sum(not t.get("reused") for t in runs) <= 5)
    return len(expected & located), len(expected), len(located - expected), int(ok and not review), review


def summarize(name, rows, truth):
    values = []
    for row in rows:
        result = audit(row, truth[row["pid"]])
        print(row["vid"], "需人工核对原答", result[-1])
        values.append(result[:4])
    print(name, len(rows), "段，空号命中、应定位、误定位、严格自动通过", list(map(sum, zip(*values))))


if __name__ == "__main__":
    truth = {g["id"]: g for g in read(sys.argv[1])}
    latest = {}
    for path in sys.argv[2:]:
        rows = read(path)
        if len({r["vid"] for r in rows}) != len(rows):
            raise ValueError("请分轮提交，单轮包含重复视频")
        summarize(path, rows, truth)
        latest.update({r["vid"]: r for r in rows})
    if len(sys.argv) > 3:
        summarize("逐段最近一次（含补测）", latest.values(), truth)
