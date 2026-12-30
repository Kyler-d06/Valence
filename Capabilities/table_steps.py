"""Finite, data-only operations. No expression evaluator or external I/O."""
from pathlib import Path

OPS = ("transpose", "reverse_rows", "reverse_columns", "complement",
       "keep_enabled", "by_time", "first_pair")


def table(x):
    if (type(x) is not list or not 1 <= len(x) <= 32 or
        any(type(row) is not list or not 1 <= len(row) <= 32 or
            len(row) != len(x[0]) or any(type(n) is not int or not 0 <= n <= 9 for n in row)
            for row in x)):
        raise ValueError("Supply a rectangular digit table, 1–32 rows and columns")


def check(p):
    if type(p) is not dict or set(p) != {"table", "steps"}:
        raise ValueError("Unexpected fields")
    table(p["table"])
    steps = p["steps"]
    if type(steps) is not list or not 1 <= len(steps) <= 8 or any(k not in OPS for k in steps):
        raise ValueError("Unknown step")


def apply(x, k):
    table(x)
    if k == "transpose":
        return [list(row) for row in zip(*x)]
    if k == "reverse_rows":
        return x[::-1]
    if k == "reverse_columns":
        return [r[::-1] for r in x]
    if k == "complement":
        return [[9-n for n in r] for r in x]
    if k == "keep_enabled":
        if len(x[0]) != 3 or any(r[2] > 1 for r in x):
            raise ValueError("Expected time, channel and binary flag")
        return [r for r in x if r[2]]
    if k == "by_time":
        return sorted(x, key=lambda r: r[0])
    if k == "first_pair" and len(x[0]) >= 2:
        return [r[:2] for r in x]
    raise ValueError("Incompatible operation")


def execute(p):
    check(p)
    states = []
    x = p["table"]
    for k in p["steps"]:
        x = apply(x, k)
        table(x)
        states.append(x)
    return {"states": states}


def verify(p, result):
    """Check each transition by coordinates or stable buckets, independently of apply."""
    check(p)
    if type(result) is not dict or set(result) != {"states"} or type(result["states"]) is not list:
        return False
    x = p["table"]
    if len(result["states"]) != len(p["steps"]):
        return False
    for k, y in zip(p["steps"], result["states"]):
        table(y)
        h, w = len(x), len(x[0])
        if k == "keep_enabled":
            if w != 3 or any(row[-1] not in (0, 1) for row in x):
                return False
            z = [row for row in x if row[-1] == 1]
        elif k == "by_time":
            z = [row for t in range(10) for row in x if row[0] == t]
        elif k == "first_pair":
            if w < 2:
                return False
            z = [[r[0], r[1]] for r in x]
        elif k == "transpose":
            z = [[x[i][j] for i in range(h)] for j in range(w)]
        else:
            z = [[x[h-i-1][j] if k == "reverse_rows" else
                  x[i][w-j-1] if k == "reverse_columns" else 9-x[i][j]
                  for j in range(w)] for i in range(h)]
        if y != z:
            return False
        x = y
    return True


def register(reg):
    key = "review.table_steps"
    if key not in reg.REGISTRY:
        reg.register(reg.Capability(key, "Review", "Replay bounded digit tables", check,
                                    lambda p: [Path(__file__)], execute, verify))
