"""Local source-only snapshots. Never run hooks or edit the original repository."""
from pathlib import Path
import hashlib
import os
import shutil
import subprocess

SKIP={".git",".hg",".svn",".venv","venv","node_modules","__pycache__","var","target","dist",
      "build",".cache",".pytest_cache",".mypy_cache",".ruff_cache",".tox","coverage",".idea",".vscode"}
ALLOW={".py",".pyi",".js",".cjs",".mjs",".ts",".tsx",".jsx",".json",".toml",".md",".html",".css",
       ".rs",".go",".java",".cpp",".c",".cs",".h",".sql",".yaml",".yml",".txt",".ini",".cfg",".sh",".vue",".svelte"}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def plain(root,rel):
    path=root/rel
    if not path.is_relative_to(root) or path.resolve()!=path or ".." in path.parts:
        raise ValueError("Redirected or invalid path")
    if path.exists() and (not path.is_file() or path.stat().st_nlink!=1):
        raise ValueError("Unexpected link or file type")
    return path


def snapshot(src,dst):
    src=Path(src).resolve(strict=True)
    if src==src.parent or not src.is_dir() or src==Path.home():
        raise ValueError("Select a project directory")
    dst.mkdir(parents=True,exist_ok=False)
    manifest={}
    size=0
    for parent,dirs,names in os.walk(src):
        parent=Path(parent)
        dirs[:]=[d for d in dirs if d.lower() not in SKIP and not d.startswith(".") and
                 (parent/d).resolve()==parent/d and parent/d!=dst]
        for name in names:
            p=parent/name
            if p.suffix.lower() not in ALLOW or name.startswith(".") or any(
                k in name.lower() for k in ("credential","token.json","secret","private-key","password")):
                continue
            if p.resolve()!=p or p.stat().st_nlink!=1:
                continue
            if p.stat().st_size>4_000_000:
                continue
            data=p.read_bytes()
            if b"\0" in data:
                continue
            size+=len(data)
            if len(manifest)>=5000 or size>64*1024**2:
                raise ValueError("Snapshot limit exceeded. Select a narrower project root.")
            rel=p.relative_to(src).as_posix()
            copy=plain(dst,rel)
            copy.parent.mkdir(parents=True,exist_ok=True)
            copy.write_bytes(data)
            manifest[rel]=digest(data)
    if not manifest:
        raise ValueError("Empty source snapshot")
    return manifest


def git(root,*args):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_ALLOW_PROTOCOL="")
    return subprocess.run([shutil.which("git"),"-c","core.longpaths=true","-c","core.autocrlf=false",
        "-c","core.hooksPath=nul","-c","user.name=Factory","-c","user.email=local@localhost",*args],
        cwd=root,capture_output=True,env=env,timeout=30,check=True,
        creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout


def baseline(root):
    git(root,"init","--template=","-q")
    git(root,"add","-f","--all")
    git(root,"commit","--allow-empty","-qm","Frozen local sources")
    return git(root,"rev-parse","HEAD").decode().strip()
