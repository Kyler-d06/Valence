"""Build only in a fresh directory. Read approved source text, never execute a checkout."""
from pathlib import Path
import json
import re
import shutil
import subprocess
from .models import FLAGS
from .repair import check,solve,source,verify,sha


def validate(task):
    units=task["units"]
    if not 1<=len(units)<=12 or not isinstance(task["chains"],list):
        raise ValueError("Invalid task size")
    seen={"index","test","con","aux","nul","prn"}
    for u in units:
        name=u["name"]
        if not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,38}",name) or name.lower() in seen or re.fullmatch("(?:com|lpt)[0-9]",name,re.I):
            raise ValueError("Duplicate, reserved or unsafe unit")
        seen.add(name.lower())
        if (not 1<=len(u["args"])<=8 or len(set(u["args"]))!=len(u["args"]) or
            any(not re.fullmatch("[a-zA-Z][a-zA-Z0-9_]{0,28}",a) for a in u["args"])):
            raise ValueError("Invalid signature")
        if not u["public"] or not u["hidden"] or len(u["goal"])>900:
            raise ValueError("Goal and public/held-out cases required")
        for args,expected in u["public"]+u["hidden"]:
            if len(args)!=len(u["args"]):
                raise ValueError("Argument count mismatch")
    if task["chains"] and any(len(u["args"])!=1 for u in units):
        raise ValueError("Composition requires unary functions")


def import_units(task,source_dir):
    """Support named exported ESM functions. Never allow a model to choose a path."""
    validate(task)
    root=Path(source_dir).resolve(strict=True)
    for u in task["units"]:
        path=root/(u["name"]+".mjs")
        if path.resolve()!=path or path.stat().st_size>4096:
            raise ValueError("Source outside supported scope")
        text=path.read_text(encoding="utf8").strip()
        match=re.fullmatch(r"export\s+function\s+(\w+)\s*\(([^)]*)\)\s*\{([\s\S]*)\}",text)
        if not match or match[1]!=u["name"] or [s.strip() for s in match[2].split(",")]!=u["args"]:
            raise ValueError("Expected one named export per file")
        u["body"]=match[3].strip()


def render(task,bodies):
    units=task["units"]
    files={u["name"]+".mjs":source(u,b) for u,b in zip(units,bodies,strict=True)}
    index=[]
    tests=["import assert from 'node:assert/strict';"]
    for u in units:
        name=u["name"]
        index.append(f"export {{ {name} }} from './{name}.mjs';")
        tests.append(f"import {{ {name} }} from './{name}.mjs';")
        for args,want in u["public"]:
            tests.append(f"assert.deepEqual({name}(...{json.dumps(args)}), {json.dumps(want)});")
    files["index.mjs"]="\n".join(index)+"\n"
    files["test.mjs"]="\n".join(tests)+"\n"
    return files


def git(repo,*args):
    import os
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull,GIT_CONFIG_NOSYSTEM="1",GIT_ALLOW_PROTOCOL="")
    return subprocess.run([shutil.which("git"),"-c","core.autocrlf=false","-c","core.hooksPath=.disabled",
        "-c","user.email=local@valence.invalid","-c","user.name=Valence",*args],cwd=repo,env=env,
        check=True,capture_output=True,timeout=15,creationflags=FLAGS).stdout


def build(task,lane,folder,policy,create=False):
    validate(task)
    if create:
        for u in task["units"]:
            u["body"]="return null;"
    bodies,events=solve(task,lane,policy,force=create)
    result=verify(task,bodies)
    repo=folder/"repo"
    repo.mkdir(parents=True,exist_ok=False)
    git(repo,"init","-q","--template=")
    if not create:
        for name,text in render(task,[u["body"] for u in task["units"]]).items():
            (repo/name).write_bytes(text.encode())
    git(repo,"add","--all")
    git(repo,"commit","--allow-empty","-qm","Isolated baseline")
    files=render(task,bodies)
    for name,text in files.items():
        (repo/name).write_bytes(text.encode())
    git(repo,"add","-N","--all")
    patch=git(repo,"diff","--no-ext-diff","--no-textconv","HEAD")
    if not patch:
        result["unchanged"]=True
    return dict(bodies=bodies,events=events,result=result,
                hashes={k:sha(v.encode()) for k,v in files.items()}),patch


def replay(task,folder,report):
    validate(task)
    files=render(task,report["bodies"])
    for name,text in files.items():
        path=folder/"repo"/name
        if path.resolve()!=path or path.read_bytes()!=text.encode() or report["hashes"][name]!=sha(text.encode()):
            raise ValueError("Staged source drift")
    result=verify(task,report["bodies"])
    return not result["failed"] and not report["result"].get("unchanged") and result==report["result"]
