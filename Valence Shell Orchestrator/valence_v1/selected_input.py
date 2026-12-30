"""Native, metadata-only selected chat input.

This is not an execution/source grant. Existing workspace and discovery
permissions stay unchanged. A chooser result never authorizes its parent,
children, contents, uploads, models, registered tools or a job.
"""
from dataclasses import dataclass
import hashlib
import json
import ntpath
import os
from pathlib import Path
import re
import sqlite3
import stat
import time
import uuid

import boundary
import discovery

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


SCHEMA="""
create table if not exists chat_selected_input(
    thread text primary key, workspace text not null, scope text not null,
    selection_id text not null, path text not null, kind text not null,
    identity text not null, selected_at real not null, expires_at real not null
);
"""
TTL=600
MAX_SIZE=512*1024*1024
ID=re.compile(r"[a-f0-9]{32}")
THREAD=re.compile(r"(?:main|[a-f0-9]{32})")
EXTENSIONS=frozenset((".txt",".md",".pdf",".docx",".csv",".tsv",".json",".toml",".yaml",".yml",
                      ".xlsx",".pptx",".py",".js",".ts",".html",".css",".rs",".go",".cpp",".c",".h",".java",
                      ".png",".jpg",".jpeg"))
_PRIVATE=re.compile(r"(?i)(?:^|[^A-Za-z0-9])(?:credentials?|passwords?|secrets?|tokens?|api[-_ ]?keys?|"
                    r"private|id[-_ ]?rsa|id[-_ ]?ed25519|authorized[-_ ]?keys|cookies?|login[-_ ]?data|"
                    r"wallets?|keyrings?|vault|ssn|bank[-_ ]?account|artex|malware|exploit\w*|phishing|"
                    r"ransomware|keylogger|botnet)(?:$|[^A-Za-z0-9])")
_SYSTEM={"windows","system32","syswow64","program files","program files (x86)","programdata",
         "appdata","system volume information","$recycle.bin","recovery","boot","efi","msocache",
         "node_modules","__pycache__","venv","vendor"}
_HIDDEN_SYSTEM_REPARSE=0x2|0x4|0x400
MENTION=re.compile(r"(?i)\b(?:(?:selected|attached|chosen) (?:file|folder|input|attachment)|"
                   r"(?:file|folder|input) (?:I|you|we) (?:selected|attached|chose)|attachment metadata)\b")

@dataclass(frozen=True)
class Choice:
    path:str
    identity:dict


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(",",":"),ensure_ascii=True,
                                     allow_nan=False).encode("utf-8")).hexdigest()


def _unique(rows):
    result={}
    for key,value in rows:
        if key in result:raise ValueError("Duplicate grant field")
        result[key]=value
    return result


def _stat(info):
    return {"device":info.st_dev,"inode":info.st_ino,"mode":info.st_mode,"size":info.st_size,
            "mtime_ns":info.st_mtime_ns,"ctime_ns":info.st_ctime_ns,"links":info.st_nlink,
            "attributes":getattr(info,"st_file_attributes",0)}


def _safe_component(name):
    return (type(name) is str and 1<=len(name)<=180 and name.isprintable()
            and not name.startswith(".") and not name.endswith((" ","."))
            and not ntpath.isreserved(name) and name.casefold() not in _SYSTEM
            and not _PRIVATE.search(name))


def _fixed_path(value):
    if (type(value) is not str or not 1<=len(value)<=512 or value.startswith(("\\\\","//"))
            or ":" in value[2:] or not value.isprintable()):
        raise ValueError("Only a bounded fixed local path may be selected.")
    p=Path(value)
    if (not p.is_absolute() or p==Path(p.anchor) or any(not _safe_component(x) for x in p.parts[1:])):
        raise ValueError("Private, system, hidden, special and root paths are not selectable.")
    if os.name=="nt":
        import ctypes
        if ctypes.windll.kernel32.GetDriveTypeW(p.anchor)!=3:
            raise ValueError("Choose a fixed local drive.")
    return p


def _plain(path):
    info=discovery.plain(path)
    if getattr(info,"st_file_attributes",0)&_HIDDEN_SYSTEM_REPARSE:
        raise ValueError("Hidden, system or redirected source.")
    return info


def workspace_scope(root,workspace):
    """Use the existing exact custom workspace mapping, never edit grants."""
    if type(workspace) is not str or not workspace or workspace=="Agentic System":
        raise ValueError("Choose an already-approved custom project workspace first.")
    root=Path(root)
    config=boundary.destination(root,root/"workspaces.json")
    if not config.is_file():raise ValueError("No approved custom project workspace is available.")
    before=discovery.plain(config)
    raw=discovery.read(config,32768)
    after=discovery.plain(config)
    if _stat(before)!=_stat(after):raise ValueError("Workspace grant changed.")
    mapping=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_unique)
    if type(mapping) is not dict or type(mapping.get(workspace)) is not str:
        raise ValueError("Choose an already-approved custom project workspace.")
    binding=discovery.workspace_binding(root,workspace)
    if binding.get("path")!=mapping[workspace]:raise ValueError("Workspace mapping changed.")
    path=_fixed_path(binding["path"])
    info=_plain(path)
    if not stat.S_ISDIR(info.st_mode) or binding["inode"]!=info.st_ino or binding["device"]!=info.st_dev:
        raise ValueError("Workspace identity changed.")
    if _stat(discovery.plain(config))!=_stat(after):raise ValueError("Workspace grant changed.")
    # A root directory's contents need not stay constant for a metadata-only
    # file selection. Bind its identity, not an unrelated sibling's mtime.
    scope=_digest([workspace,binding,hashlib.sha256(raw).hexdigest(),_stat(after)])
    return path,scope


def selection_identity(value,kind,approved_root):
    """Read metadata only, no target file opens, hashes or directory listing."""
    if kind not in ("file","folder"):raise ValueError("Unsupported selection kind.")
    path=_fixed_path(value);root=_fixed_path(str(approved_root))
    if not path.is_relative_to(root):raise ValueError("Choose an input within the approved project workspace.")
    # Validate every ancestor within the grant, not only the final leaf.
    for parent in reversed(path.parents):
        if parent.is_relative_to(root):
            parent_info=_plain(parent)
            if not stat.S_ISDIR(parent_info.st_mode):raise ValueError("Redirected source parent.")
    info=_plain(path)
    if kind=="file":
        if (not stat.S_ISREG(info.st_mode) or info.st_nlink!=1 or path.suffix.casefold() not in EXTENSIONS
                or not 0<=info.st_size<=MAX_SIZE):
            raise ValueError("Unsupported, linked or oversized file.")
    elif not stat.S_ISDIR(info.st_mode):
        raise ValueError("Choose an exact local folder.")
    if _stat(_plain(path))!=_stat(info):raise ValueError("Selected source changed during inspection.")
    return _stat(info)


def choose_native(kind,workspace,approved_root):
    """Native OS chooser followed by explicit local consent; no HTTP path."""
    import tkinter as tk
    from tkinter import filedialog,messagebox
    try:parent=tk.Tk()
    except tk.TclError as exc:raise RuntimeError("Native chooser unavailable") from exc
    parent.withdraw()
    try:
        try:parent.attributes("-topmost",True)
        except tk.TclError:pass
        if kind=="folder":
            value=filedialog.askdirectory(parent=parent,initialdir=str(approved_root),mustexist=True,
                                          title="Choose one folder inside this approved project")
        else:
            types=tuple("*"+suffix for suffix in sorted(EXTENSIONS))
            value=filedialog.askopenfilename(parent=parent,initialdir=str(approved_root),
                title="Choose one file inside this approved project",filetypes=[("Supported files",types)])
        if not value:return None
        info=selection_identity(value,kind,approved_root)
        message=(f"Select {Path(value)} for this conversation in {workspace}?\n\n"
                 "The exact selection is valid for up to ten minutes. Metadata shown in chat stays local. "
                 "No file contents or folder children will be read, no additional access granted, "
                 "and nothing will be uploaded or executed.")
        if not messagebox.askyesno("Read-only chat selection",message,parent=parent,default="no"):
            return None
        if selection_identity(value,kind,approved_root)!=info:raise ValueError("Selected source changed before approval.")
        return Choice(str(Path(value)),info)
    except tk.TclError as exc:raise RuntimeError("Native chooser unavailable") from exc
    finally:
        try:parent.destroy()
        except tk.TclError:pass


def _row(db,s):
    return db.execute("select * from chat_selected_input where thread=?",(s.thread,)).fetchone()


def _public(row):
    info=json.loads(row["identity"])
    return dict(id=row["selection_id"],kind=row["kind"],name=Path(row["path"]).name,
                size_bytes=info["size"] if row["kind"]=="file" else None,
                modified_at=info["mtime_ns"]/1e9,expires_at=row["expires_at"],
                metadata_only=True,thread=row["thread"],workspace=row["workspace"])


def _forget(db,s,row):
    if row:
        try:
            with db:db.execute("delete from chat_selected_input where thread=? and selection_id=?",
                               (s.thread,row["selection_id"]))
        except (sqlite3.Error,KeyError,IndexError):pass


def current(db,s,workspace):
    """Revalidate exact persisted selection against current scope, no contents."""
    if type(workspace) is not str or type(s.thread) is not str or not THREAD.fullmatch(s.thread):return None
    row=None
    try:
        row=_row(db,s)
        if not row or row["workspace"]!=workspace:return None
        if (type(row["selection_id"]) is not str or not ID.fullmatch(row["selection_id"])
                or not row["selected_at"]<=time.time()<row["expires_at"]
                or row["expires_at"]-row["selected_at"]!=TTL):
            _forget(db,s,row);return None
        root,scope=workspace_scope(s.root,workspace)
        if scope!=row["scope"] or selection_identity(row["path"],row["kind"],root)!=json.loads(row["identity"]):
            _forget(db,s,row);return None
        if workspace_scope(s.root,workspace)!=(root,scope):
            _forget(db,s,row);return None
        return _public(row)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,RuntimeError,sqlite3.Error):
        _forget(db,s,row);return None


def _result(status,selection=None,reason=None):
    response=dict(status=status,selection=selection)
    if reason:response["reason"]=reason
    return response


def manage(s,db,d):
    """Exact native controller; rejects all web-supplied paths/metadata."""
    op=d.get("op");workspace=d.get("workspace");thread=d.get("thread")
    required={"op","thread","workspace"}|({"selection_id"} if op=="input-remove" else set())
    if (set(d)!=required or type(thread) is not str or not THREAD.fullmatch(thread)
            or thread!=s.thread or type(workspace) is not str
            or op not in ("input-selection","input-select-file","input-select-folder","input-remove")):
        raise ValueError("Use the native selected-input controls with the current conversation and workspace.")
    if op=="input-remove":
        token=d["selection_id"]
        if type(token) is not str or not ID.fullmatch(token):raise ValueError("Invalid selected input identity.")
        if s.inspection:return _result("held",current(db,s,workspace),"Inspection only.")
        with db:
            count=db.execute("delete from chat_selected_input where thread=? and workspace=? and selection_id=?",
                             (s.thread,workspace,token)).rowcount
        if count==1:return _result("removed")
        return _result("held",current(db,s,workspace),"The selection was replaced or belongs to a different conversation/workspace.")
    if op=="input-selection":
        try:workspace_scope(s.root,workspace)
        except (ValueError,TypeError,KeyError,OSError,RuntimeError):
            current(db,s,workspace)  # invalidate a now-revoked exact selection
            return _result("held",reason="Choose an already-approved custom project workspace first.")
        return _result("current",current(db,s,workspace))
    if s.inspection:return _result("held",reason="Inspection only.")
    if not discovery.PICKER.acquire(False):
        return _result("held",current(db,s,workspace),"Finish the active native chooser first.")
    try:
        root,scope=workspace_scope(s.root,workspace)
        kind="file" if op=="input-select-file" else "folder"
        choice=choose_native(kind,workspace,root)
        if choice is None:return _result("cancelled",current(db,s,workspace))
        if type(choice) is not Choice:raise ValueError("Native selection missing.")
        identity=selection_identity(choice.path,kind,root)
        if identity!=choice.identity or workspace_scope(s.root,workspace)!=(root,scope):
            raise ValueError("Selected input or workspace grant changed.")
        now=time.time();token=uuid.uuid4().hex
        with db:
            db.execute("insert or replace into chat_selected_input values(?,?,?,?,?,?,?,?,?)",
                       (s.thread,workspace,scope,token,choice.path,kind,json.dumps(identity),now,now+TTL))
        selection=current(db,s,workspace)
        if not selection or selection["id"]!=token:
            with db:db.execute("delete from chat_selected_input where thread=? and selection_id=?",(s.thread,token))
            return _result("held",reason="The selected input changed; choose it again.")
        return _result("selected",selection)
    except (ValueError,TypeError,KeyError,AttributeError,OSError,RuntimeError,sqlite3.Error):
        return _result("held",current(db,s,workspace),
                       "Select a supported ordinary file or folder within an already-approved custom project workspace. "
                       "Private, system, hidden, redirected, linked, network and out-of-scope inputs are held.")
    finally:
        discovery.PICKER.release()


def mentions(text):
    return type(text) is str and bool(MENTION.search(text))


def chat(db,s,workspace,token,text):
    """No selected-file reader/registered adapter is authorized by this chip."""
    selected=current(db,s,workspace)
    if type(token) is not str or not ID.fullmatch(token) or not selected or token!=selected["id"]:
        return _result("held",reason="Select the exact file or folder again using the native chooser in this conversation and workspace.")
    # All queries with an attached input are intentionally inert. Metadata
    # answers do not claim content comprehension or an independently verified
    # file operation; use explicit existing reviewed tools separately.
    name=selected["name"];kind=selected["kind"]
    body=f'Selected {kind}: {name}.'
    if kind=="file":body+=f' Size: {selected["size_bytes"]} bytes.'
    body+=" This is metadata only. No contents or child paths were read. A selected input cannot yet be passed automatically to a reader, model or tool. Choose Project review for a separate local request; no job or further access was authorized."
    return _result("metadata_only",selected,body)

def confirm_review(message):
    """One foreground decision. No chat or repository data can substitute."""
    import tkinter as tk
    from tkinter import messagebox
    try:
        parent = tk.Tk()
        try:
            parent.withdraw()
            parent.attributes("-topmost", True)
            return messagebox.askyesno("Valence | One local project review", message,
                                       parent=parent, default="no")
        finally:
            parent.destroy()
    except tk.TclError:
        return False
