"""Trusted fixture broker and the v1 data-only mock interface."""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
from team_profiles import PROFILE_LABELS

CONTRACT = "valence.step/1"
SCHEMA = "valence.receipt/1"
VERIFIER = "greeting.cpu/1"
BASE = b"Hello, world!\n"
EXPECTED = b"Hello, Valence!\n"
TARGET = "repo/greeting.txt"
STEPS = ("plan", "execute", "verify", "audit")
PROFILES = {"standard": "Update greeting", "failure": "Incorrect greeting", "quick": "Update without plan"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


@dataclass(frozen=True)
class Request:
    step: str
    payload: str  # fresh JSON snapshot, no handles, paths or inherited conversation
    version: str = CONTRACT


def mock(request):
    if request.version != CONTRACT:
        raise ValueError("Unsupported contract")
    data = json.loads(request.payload)
    if request.step == "plan":
        return [{"step": s, "goal": g} for s, g in zip(STEPS[1:], (
            "Edit the greeting", "Compare the exact bytes", "Inspect the diff"))]
    if request.step == "execute":
        return {"tool": "write_greeting", "path": TARGET,
                "text": "Hello?\n" if data["profile"] == "failure" else "Hello, Valence!\n"}
    if request.step == "verify":
        return "pass" if data["actual"] == EXPECTED.decode() else "fail"
    if request.step == "audit":
        return "clear" if "+Hello, Valence!" in data["diff"] else "Unexpected greeting"
    raise ValueError("Unknown step")


def checked(root, relative):
    # All file names come from broker constants and integer database IDs.
    path = root / relative
    if not path.is_relative_to(root) or path.resolve() != path or ".." in path.parts:
        raise PermissionError("Path outside scope or redirected")
    if path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
        raise PermissionError("Unsafe file")
    return path


def validate_edit(step, proposal):
    if (step != "execute" or type(proposal) is not dict
            or set(proposal) != {"tool", "path", "text"}
            or proposal["tool"] != "write_greeting" or proposal["path"] != TARGET
            or type(proposal["text"]) is not str or len(proposal["text"]) > 120):
        raise PermissionError("Tool or target denied")


def edit(root, step, proposal):
    validate_edit(step, proposal)
    checked(root, TARGET).write_bytes(proposal["text"].encode())


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    return subprocess.run(
        [shutil.which("git") or "git", "-c", "core.autocrlf=false",
         "-c", "core.hooksPath=.disabled", "-c", "user.name=Valence",
         "-c", "user.email=fixture@localhost", *args],
        cwd=repo, env=env, capture_output=True, check=True, timeout=15,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout


def execute(folder, proposal):
    validate_edit("execute", proposal)
    target = checked(folder, TARGET)
    repo = target.parent
    repo.mkdir()  # never reuse an existing checkout
    git(repo, "init", "-q", "--template=")
    target.write_bytes(BASE)
    git(repo, "add", "--", "greeting.txt")
    git(repo, "commit", "-qm", "Baseline")
    edit(folder, "execute", proposal)
    patch = git(repo, "diff", "--no-ext-diff", "--no-textconv", "HEAD", "--", "greeting.txt")
    return target.read_bytes(), patch


FILES = {"plan": "plan.json", "artifact": TARGET, "diff": "change.diff", "log": "run.log"}
FILES.update({"team_csv":"cases.csv","package":"report.json", **{n:"repo/"+n for n in
              ("blocks.mjs","price.mjs","queueSeverity.mjs","queueAdvice.mjs","index.mjs","test.mjs")}})


def folder_for(root, attempt):
    return root / "runs" / str(int(attempt))


def record(root, attempt, kind, data):
    path = checked(root, f"runs/{attempt}/{FILES[kind]}")
    if not FILES[kind].startswith("repo/"):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
    return {"path": path.relative_to(root).as_posix(), "sha256": digest(data),
            "bytes": len(data)}


def read_files(root, attempt, files):
    contents = {}
    error = None
    for kind, info in files.items():
        if kind not in FILES:
            return {}, "Coding specification unavailable"
        relative = f"runs/{attempt}/{FILES[kind]}"
        if info["path"] != relative:
            error = error or f"{kind} path changed"
            continue
        try:
            with checked(root, relative).open("rb") as stream:
                data = stream.read(info["bytes"] + 1)
        except FileNotFoundError:
            error = error or f"{kind} missing"
            continue
        except (OSError, RuntimeError):
            error = error or f"{kind} inaccessible or redirected"
            continue
        if digest(data) != info["sha256"]:
            error = error or f"{kind} changed"
            continue
        contents[kind] = data.decode("utf-8")
    return contents, error

