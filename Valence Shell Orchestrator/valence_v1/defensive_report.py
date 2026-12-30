"""Pure, review-only defensive incident evidence summaries.

Caller supplies explicitly reviewed JSON/CSV bytes, not a path. This module
does not read files, execute actions, contact networks, change settings or
collect evidence. A matching digest binds bytes; it is not an identity,
authorization token, or proof that the records themselves are true.
"""
import csv
import hashlib
import io
import json
import re
from collections import Counter, defaultdict

POLICY_ID = "incident-evidence-review/1"
POLICY = {
    "timeline": "Review whether the incident timeline is documented.",
    "asset_scope": "Confirm the documented affected asset scope with its owner.",
    "containment_review": "Review documented containment decisions with the responsible owner.",
    "recovery_validation": "Review documented recovery validation with the responsible owner.",
    "owner_assignment": "Confirm the documented responsible owner.",
}
STATUS = ("documented", "missing", "unknown")
FIELDS = ("incident_id", "control", "status")
MAX_BYTES = 65536
MAX_ROWS = 128


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    out = {}
    for key, val in pairs:
        require(key not in out, "Duplicate JSON field")
        out[key] = val
    return out


def parse_evidence(raw, approved_sha256, encoding):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, "Evidence byte budget")
    require(type(approved_sha256) is str and
            re.fullmatch(r"[0-9a-f]{64}", approved_sha256) is not None and
            digest(raw) == approved_sha256, "Exact source review is required")
    require(encoding in ("json", "csv"), "Only JSON or CSV evidence")
    try:
        data = raw.decode("utf-8", errors="strict")
        if encoding == "json":
            rows = json.loads(data, object_pairs_hook=unique_object,
                              parse_constant=lambda _: require(False, "Invalid JSON constant"))
        else:
            reader = csv.reader(io.StringIO(data, newline=""), strict=True)
            require(next(reader, None) == list(FIELDS), "Unexpected CSV header")
            rows = []
            for row in reader:
                require(len(row) == 3 and len(rows) < MAX_ROWS, "CSV row budget/schema")
                rows.append(dict(zip(FIELDS, row)))
    except (csv.Error, UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Invalid evidence encoding") from exc
    require(type(rows) is list and 0 < len(rows) <= MAX_ROWS, "Evidence row budget")
    seen = set()
    result = []
    for row in rows:
        require(type(row) is dict and set(row) == set(FIELDS) and
                all(type(row[f]) is str for f in FIELDS), "Unexpected evidence fields")
        incident, control, status = (row[f] for f in FIELDS)
        require(re.fullmatch(r"INC-[0-9]{1,8}", incident) is not None and
                control in POLICY and status in STATUS, "Unsupported evidence values")
        require((incident, control) not in seen, "Repeated incident control")
        seen.add((incident, control))
        result.append((incident, control, status))
    return result


def _base(approved_sha256, encoding):
    return dict(schema="defensive-review-report/1", policy=POLICY_ID,
                source_sha256=approved_sha256, encoding=encoding,
                authority="review-only", actions_started=0,
                limitation="Reported documentation coverage only; no control effectiveness verified.")


def _counts(states):
    counts = {state:states.count(state) for state in STATUS}
    counts["absent"] = states.count("absent")
    return counts


def report(raw, approved_sha256, encoding="json"):
    rows = parse_evidence(raw, approved_sha256, encoding)
    data = defaultdict(dict)
    for incident, control, status in rows:
        data[incident][control] = status
    incidents = []
    for incident, observed in sorted(data.items()):
        controls = {c:observed.get(c, "absent") for c in POLICY}
        counts = _counts(list(controls.values()))
        incidents.append(dict(incident_id=incident, controls=controls, counts=counts,
                              coverage=dict(documented=counts["documented"], expected=len(POLICY)),
                              checklist=[dict(control=c, status=s, review=POLICY[c])
                                         for c,s in controls.items() if s != "documented"]))
    total = dict(documented=sum(i["coverage"]["documented"] for i in incidents),
                 expected=len(incidents)*len(POLICY))
    return _base(approved_sha256, encoding) | {
        "incidents":incidents, "coverage":total, "rows":len(rows)}


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def verify(raw, approved_sha256, encoding, proposed):
    """Replay typed source and independently tally coverage and checklist.

    Shares strict schema parser and static policy, but does not call report()
    or its aggregation helper. Exact canonical equality catches extra fields,
    false completion claims, altered statuses, summaries and review text.
    """
    try:
        rows = parse_evidence(raw, approved_sha256, encoding)
        index = {(i,c):s for i,c,s in rows}
        ids = sorted({i for i,_,_ in rows})
        incidents = []
        for i in ids:
            controls = {}
            checklist = []
            tally = Counter()
            for c, message in POLICY.items():
                status = index.get((i,c), "absent")
                controls[c] = status
                tally[status] += 1
                if status != "documented":
                    checklist.append({"control":c, "status":status, "review":message})
            counts = {s:tally[s] for s in (*STATUS, "absent")}
            if sum(counts.values()) != len(POLICY):
                return False
            incidents.append({"incident_id":i,"controls":controls,"counts":counts,
                              "coverage":{"documented":tally["documented"],"expected":len(POLICY)},
                              "checklist":checklist})
        coverage = {"documented":sum(1 for _,_,s in rows if s == "documented"),
                    "expected":len(ids)*len(POLICY)}
        expected = _base(approved_sha256, encoding) | {
            "incidents":incidents,"coverage":coverage,"rows":len(index)}
        return type(proposed) is dict and canonical(proposed) == canonical(expected)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return False
