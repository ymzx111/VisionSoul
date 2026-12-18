"""Check Python block indentation against numbered editor rows in sampled frames."""
from collections import defaultdict

from PIL import Image


def _row_starts(path):
    import numpy as np

    with Image.open(path) as image:
        gray = np.asarray(image.convert("L"), dtype=np.int16)
    gray = gray[:, :gray.shape[1] * 4 // 5]
    ink = abs(gray - gray[:, :8].mean(axis=1)[:, None]) > 37
    y = np.flatnonzero(ink.sum(axis=1) > 2)
    if not y.size:
        return []
    rows = []
    for group in np.split(y, np.flatnonzero(np.diff(y) > 2) + 1):
        x = np.flatnonzero(ink[group].any(axis=0))
        gaps = np.flatnonzero(np.diff(x) > max(6, len(group) // 2))
        if gaps.size and x[gaps[0]] < gray.shape[1] // 8:
            edge = gaps[0]
            rows.append((int(group[0]), int(x[edge]), int(x[edge + 1])))
    return rows


def aligned_blocks(lines, labels, paths):
    """Only accept repeated, unambiguous full layouts with a stable gutter."""
    from statistics import median

    if not 7 <= len(lines) <= 100 or any(not line.strip() or "\t" in line for line in lines):
        return set()
    levels = [len(line) - len(line.lstrip()) for line in lines]
    targets = [i for i in labels if i and lines[i-1].split("#")[0].rstrip().endswith(":")
               and levels[i] > levels[i-1]]
    if not targets:
        return set()
    votes = defaultdict(list)
    for path in paths:
        try:
            rows = _row_starts(path)
        except (OSError, ImportError, ValueError):
            continue
        for start in range(len(rows) - len(lines) + 1):
            y, gutter, x = zip(*rows[start:start + len(lines)])
            steps = [b-a for a, b in zip(y, y[1:])]
            if max(gutter)-min(gutter) > 3 or max(steps) > 1.35 * min(steps):
                continue
            for i in targets:
                groups = defaultdict(list)
                for j, level in enumerate(levels):
                    if j != i:
                        groups[level].append(x[j])
                if not all(groups[k] for k in (levels[i], levels[i-1])):
                    continue
                base = median(groups[levels[i-1]])
                child = median(groups[levels[i]])
                if child-base < 10 or any(max(v)-min(v) > 5 for v in groups.values()):
                    continue
                votes[i].append(abs(x[i]-base) <= 3)
    return {i for i, hits in votes.items() if len(hits) >= 2 and all(hits)}
