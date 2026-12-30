"""Shared advisory decisions. No listener, free-form tool calls or remote fallback."""
import hashlib
import json
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import fixture as fx
from resources import shortage

BASE = Path(__file__).resolve().parent
HOME = BASE / "var" / "jevos-v4" / "jev"
PINS = {}  # No bundled runtime or trusted public qualification.
MODEL = "jevos-v4"
VERSION = "valence.escalation/1"
QUESTION = "Does the evidence indicate a defect requiring investigation?"


def validate_install():
    raise FileNotFoundError("JevOS runtime not admitted in public source distribution")


def decide(root, payload):
    validate_install()
    with TemporaryDirectory(dir=root, prefix="jev-") as temp:
        request = Path(temp) / "request.json"
        request.write_bytes(payload)
        out = subprocess.run([str(HOME / "jev.exe"), "decide", str(request)],
                             cwd=HOME, stdin=subprocess.DEVNULL, capture_output=True,
                             check=True, timeout=45,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if len(out.stdout) > 4096:
            raise ValueError("Oversized response")
        return json.loads(out.stdout)


def score(result):
    if result["model"] != MODEL or set(result["answers"]) != {"concern"}:
        raise ValueError("Unexpected decision model or question")
    answer = result["answers"]["concern"]
    p = answer["noul"]
    if (set(answer) != {"type", "noul"} or answer["type"] != "noul"
            or type(p) not in (int, float) or not 0 <= p <= 1):
        raise ValueError("Invalid probability")
    return p


def review(root, receipt, audit, diff, requested, readings, limits):
    """Called only by the foreground worker with current, verified file hashes."""
    status = receipt["envelope"]["verification"]
    if status == "fail":
        trigger = "verification_failed"
    elif audit != "clear":
        trigger = "audit_concern"
    elif requested:
        trigger = "requested"
    else:
        return None
    state = fx.canonical({"verification": status, "audit": audit, "diff": diff[:1600]})
    payload = fx.canonical({"model": "jev-latest", "state": state, "questions": {
        "concern": {"type": "noul", "instructions": QUESTION}}}).encode()
    record = dict(version=VERSION, model=MODEL, trigger=trigger, receipt_id=receipt["id"],
                  request_hash=fx.digest(payload), probability=None, route="human_review",
                  model_hash=PINS["model/openvino_model.bin"])
    start = time.monotonic()
    try:
        minimum = limits | {"ram": max(2048, limits["ram"])}
        reason = shortage(readings(), minimum, False)
        if reason:
            record.update(status="resource_wait", reason=reason)
        else:
            p = score(decide(root, payload))
            record.update(status="scored", probability=p)
            if p >= 0.8:
                record["route"] = "investigate"
            elif p <= 0.2 and trigger == "requested":
                record["route"] = "routine_review"
    except FileNotFoundError:
        record.update(status="unavailable")
    except PermissionError:
        record.update(status="integrity_error")
    except subprocess.TimeoutExpired:
        record.update(status="timeout")
    except (KeyError, TypeError, ValueError, RecursionError):
        record.update(status="invalid_response")
    except (OSError, subprocess.SubprocessError):
        record.update(status="runtime_error")
    record["elapsed_ms"] = round((time.monotonic() - start) * 1000)
    return record
