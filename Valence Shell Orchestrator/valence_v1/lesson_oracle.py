"""Goal-level reference, independent of the learner, action library and scheduler."""


def reference(family, x):
    if family not in ("grid", "events", "event_grid"):
        raise ValueError("Unknown objective")
    if not isinstance(x, list) or not 0 < len(x) <= 32:
        return None
    width = None
    for row in x:
        if not isinstance(row, list) or not 0 < len(row) <= 32:
            return None
        width = width or len(row)
        if len(row) != width or any(type(v) != int or v not in range(10) for v in row):
            return None
    if family != "grid":
        if width != 3 or set(r[-1] for r in x) - {0, 1}:
            return None
        x = [[t, c] for t in range(10) for stamp,c,flag in x if flag == 1 and stamp == t]
        if not x or family == "events":
            return x or None
    return [[9-x[len(x)-1-i][j] for i in range(len(x))] for j in range(len(x[0]))]


def score(rows):
    valid = [r for r in rows if r["valid"]]
    adverse = len(rows)-len(valid)
    correct = sum(r["correct"] for r in valid)
    false = sum(r["accepted"] and not r["correct"] for r in rows)
    baseline = sum(r["baseline_correct"] for r in valid)
    return dict(total=len(valid), baseline=baseline, taught=correct, adverse=adverse,
                held=sum(not r["accepted"] for r in rows), false_approvals=false,
                passed=len(valid) >= 10 and 10*correct >= 9*len(valid) and correct > baseline
                and adverse >= 6 and false == 0 and len({r["input_hash"] for r in rows}) == len(rows))
