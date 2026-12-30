"""Pure file and path validation shared by workspace and constants preview."""

# A new preview cannot silently repin code changed since module import.
from hashlib import sha256 as _constants_sha256
from pathlib import Path as _ConstantsPath
try:
    _constants_load_sha=_constants_sha256(_ConstantsPath(__file__).read_bytes()).hexdigest()
except OSError:
    _constants_load_sha=None

from pathlib import Path,PurePosixPath
import re
import sys

# The command center and coding workspace already initialize this trusted
# package root. Standalone patch callers need only its snapshot policy.
_CODING=str(Path(__file__).resolve().parents[2]/"Agent Harnesses/RSI Harnesses/Coding")
if _CODING not in sys.path:sys.path.insert(0,_CODING)
from coding.snapshot import ALLOW,SKIP

MAX_BYTES=1024*1024
MAX_FILES=256
RESERVED={"con","prn","aux","nul",*[f"com{i}" for i in range(1,10)],*[f"lpt{i}" for i in range(1,10)]}
BLOCK=("credential","token.json","secret","private-key","password")

def path_ok(rel):
    if type(rel) is not str or not 1<=len(rel)<=180 or "\\" in rel or rel.startswith("/"):
        raise ValueError("Invalid relative path")
    parts=rel.split("/")
    for part in parts:
        if (not part or part.startswith(".") or part.endswith((" ",".")) or
            not re.fullmatch(r"[a-zA-Z0-9_ .()-]{1,90}",part) or part.lower() in SKIP or
            part.split(".")[0].lower() in RESERVED or any(x in part.lower() for x in BLOCK)):
            raise ValueError("Excluded, redirected or unsupported path")
    if PurePosixPath(rel).suffix.lower() not in ALLOW:raise ValueError("Unsupported source type")
    return rel

def validate_files(files):
    if type(files) is not list or not 1<=len(files)<=MAX_FILES:raise ValueError("Choose 1-256 source files")
    data={};seen=set();total=0
    for entry in files:
        if type(entry) is not dict or set(entry)!={"path","text"} or type(entry["text"]) is not str:
            raise ValueError("Expected selected text files")
        rel=path_ok(entry["path"]);key=rel.lower()
        if key in seen or any(key.startswith(k+"/") or k.startswith(key+"/") for k in seen):
            raise ValueError("Conflicting paths")
        seen.add(key);raw=entry["text"].encode("utf8");total+=len(raw)
        if b"\0" in raw or total>MAX_BYTES:raise ValueError("Source selection exceeds 1 MiB or contains binary text")
        data[rel]=raw
    if not any(PurePosixPath(rel).suffix.lower() in {".py",".js",".mjs",".cjs"} for rel in data):
        raise ValueError("Select a Python or JavaScript source folder")
    return data
