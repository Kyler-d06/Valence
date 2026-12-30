"""Offline review return. No signing authority, network, holdout input store or promotion."""
import json
from pathlib import Path
import re
from goal_engine import digest, sha
import lesson_oracle as oracle

# Empty until the operator provisions separate trusted public keys through review.
# Never accept keys, titles or permissions from the teacher or result envelope.
CUSTODIAN = None
INDEPENDENT_REVIEWER = None


def insist(value):
    if not value:
        raise ValueError("Independent review held")


def verify(key, signature, message):
    insist(key and type(signature) is str and re.fullmatch("[0-9a-f]{128}", signature))
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key)).verify(
            bytes.fromhex(signature), digest(message).encode("ascii"))
    except InvalidSignature:
        raise ValueError("Untrusted reviewer") from None


def freeze(db, lesson_id):
    import learning as l
    _, family, lesson = l.current(db, lesson_id)
    l.retrieve(db, family, lesson_id)
    insist("independent-reviewer" not in lesson["teachers"])
    row = db.execute("""select src from edges join facts on src=id
                        where kind='transfer' and dst=?""", (lesson_id,)).fetchone()
    insist(row)
    _, _, stats = l.current(db, row[0])
    insist(stats["passed"] and stats["teacher_key"] == lesson_id)
    seen = {digest(json.loads(b)["input"]) for b, in db.execute("select body from facts where kind='demo'")}
    exclusions = Path(__file__).with_name("lesson_exclusions.json")
    seen.update(json.loads(exclusions.read_bytes()))
    for raw, in db.execute("select body from facts where kind in ('lesson_use','counterexample')"):
        attempts = json.loads(raw)
        if "input_hash" in attempts:
            seen.add(attempts["input_hash"])
        seen.update(attempts.get("inputs", []))
    for prior, in db.execute("select pins from facts where kind='independent'"):
        for path,h in json.loads(prior).items():
            insist(sha(Path(path)) == h)
            seen.update(r["input_hash"] for r in json.loads(Path(path).read_bytes())["rows"])
    for name, in db.execute("select pins from facts where kind='transfer'"):
        for path,h in json.loads(name).items():
            if path.endswith(".transfer.json"):
                insist(sha(Path(path)) == h)
                proof = json.loads(Path(path).read_bytes())
                seen.add(proof["calibration"]["input_hash"])
                seen.update(r["input_hash"] for r in proof["cases"])
    for raw, in db.execute("select plan from jobs where json_extract(plan,'$.name')='lesson-replay'"):
        seen.add(digest(json.loads(raw)["tasks"][0]["params"]["table"]))
    return dict(schema="freeze/1", lesson=lesson_id, version=lesson["version"],
                baseline=stats["baseline_revision"], family=family, excluded=sorted(seen),
                local_proof=row[0], oracle=sha(Path(oracle.__file__)), gate=sha(Path(__file__)))


def check(frozen, envelope):
    insist(CUSTODIAN and INDEPENDENT_REVIEWER and CUSTODIAN != INDEPENDENT_REVIEWER)
    insist(set(envelope) == {"commitment", "commit_signature", "rows", "score_signature", "audit_signature"})
    rows = envelope["rows"]
    insist(type(rows) is list and 16 <= len(rows) <= 128)
    for r in rows:
        insist(type(r) is dict and set(r) == {"input_hash","valid","accepted","correct","baseline_correct"})
        insist(type(r["input_hash"]) is str and re.fullmatch("[a-f0-9]{64}", r["input_hash"]))
        insist(all(type(r[k]) is bool for k in r if k != "input_hash"))
        insist(not r["correct"] or r["valid"] == r["accepted"])
        insist(r["input_hash"] not in frozen["excluded"])
    commitment = digest([r["input_hash"] for r in rows])
    insist(envelope["commitment"] == commitment)
    verify(CUSTODIAN, envelope["commit_signature"], ["sealed/1", frozen, commitment])
    verify(CUSTODIAN, envelope["score_signature"], ["oracle/1", frozen, commitment, rows])
    verify(INDEPENDENT_REVIEWER, envelope["audit_signature"], ["independent-reviewer/1", frozen, envelope["score_signature"]])
    return oracle.score(rows)


def accept(db, lesson_id, path):
    import learning as l
    frozen = freeze(db, lesson_id)
    insist(path.stat().st_size <= 65536)
    raw = path.read_bytes()
    insist(len(raw) <= 65536)
    envelope = json.loads(raw)
    stats = check(frozen, envelope)
    insist(path.read_bytes() == raw)
    if not stats["passed"]:
        l.withdraw(db, lesson_id, "regression")
    return l.graph.record(db, "independent", frozen["family"], dict(frozen=frozen, stats=stats),
                          "reviewable" if stats["passed"] else "regressed",
                          {str(path.resolve()):sha(path)}, sorted([lesson_id, frozen["local_proof"]]))


def status(db, key):
    import learning as l
    row = db.execute("""select src,pins from edges join facts on src=id
                        where dst=? and kind='independent' order by facts.rowid desc limit 1""", (key,)).fetchone()
    if row:
        _, _, body = l.current(db, row[0])
        path, = json.loads(row[1])
        insist(body["frozen"]["lesson"] == key and body["frozen"]["gate"] == sha(Path(__file__)))
        stats = check(body["frozen"], json.loads(Path(path).read_bytes()))
        insist(stats == body["stats"] and stats["passed"])
        return stats
