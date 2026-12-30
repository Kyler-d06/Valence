"""Metadata-only members of an explicitly selected folder. Never opens member contents."""
import json
from pathlib import Path
import sqlite3
import time
import uuid

import discovery
import selected_input as inp

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


SCHEMA = """
create table if not exists selected_member_sets(
    parent text primary key, revision integer not null
);
create table if not exists selected_members(
    parent text not null, id text primary key, path text not null,
    identity text not null, unique(parent,path)
);
create trigger if not exists forget_member_set after delete on chat_selected_input
begin
    delete from selected_members where parent=old.selection_id;
    delete from selected_member_sets where parent=old.selection_id;
end;
create trigger if not exists replace_member_set after insert on chat_selected_input
begin
    delete from selected_members where parent not in (select selection_id from chat_selected_input);
    delete from selected_member_sets where parent not in (select selection_id from chat_selected_input);
end;
"""
OPS = ("input-members", "input-add-members", "input-remove-member")
EXTENSIONS = frozenset((".txt", ".md", ".csv"))
MAX_FILES, MAX_FILE, MAX_TOTAL = 8, 65536, 131072


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def member_identity(path, folder):
    path = Path(path)
    require(path.parent == folder and path.suffix.casefold() in EXTENSIONS,
            "Choose direct text or CSV files inside the selected folder.")
    identity = inp.selection_identity(str(path), "file", folder)
    require(identity["size"] <= MAX_FILE, "Choose files up to 64 KiB each.")
    return identity


def check_parent(s, row):
    root, scope = inp.workspace_scope(s.root, row["workspace"])
    require(scope == row["scope"] and row["kind"] == "folder"
            and row["selected_at"] <= time.time() < row["expires_at"]
            and row["expires_at"]-row["selected_at"] == inp.TTL
            and inp.selection_identity(row["path"], "folder", root) == json.loads(row["identity"]),
            "Folder selection expired, changed or revoked.")
    return Path(row["path"])


def validate_rows(rows, folder):
    names=set(); physical=set(); total=0
    require(len(rows)<=MAX_FILES,"Choose up to eight members.")
    for row in rows:
        path=Path(row["path"]); identity=json.loads(row["identity"])
        require(inp.ID.fullmatch(row["id"]) and member_identity(path,folder)==identity,
                "A selected member changed. Replace the folder selection.")
        name=path.name.casefold(); physical_id=(identity["device"],identity["inode"])
        require(name not in names and physical_id not in physical,"Member duplicates are not allowed.")
        names.add(name);physical.add(physical_id);total+=identity["size"]
    require(total<=MAX_TOTAL,"Combined member limit is 128 KiB.")


def _read(db,s,row):
    # No grant or content token is produced. Snapshot includes exact internal
    # paths/identities solely for future independent, separately consented review.
    current=inp._row(db,s)
    require(current is not None and tuple(current)==tuple(row),"Folder selection replaced.")
    folder=check_parent(s,row)
    parent=row["selection_id"]
    revision=db.execute("select revision from selected_member_sets where parent=?",(parent,)).fetchone()
    rows=[dict(v) for v in db.execute("select id,path,identity from selected_members where parent=? order by rowid",(parent,))]
    require(not rows or revision is not None,"Member set is incomplete.")
    rev=revision[0] if revision else 0
    require(type(rev) is int and 0<=rev<2**53-1,"Invalid member-set revision.")
    validate_rows(rows,folder)
    check_parent(s,row)
    latest=inp._row(db,s)
    require(latest is not None and tuple(latest)==tuple(row) and revision==db.execute("select revision from selected_member_sets where parent=?",(parent,)).fetchone()
            and rows==[dict(v) for v in db.execute("select id,path,identity from selected_members where parent=? order by rowid",(parent,))], "Member set changed.")
    return dict(parent=parent,revision=rev,thread=row["thread"],workspace=row["workspace"],
                scope=row["scope"],parent_path=row["path"],parent_identity=row["identity"],selected_at=row["selected_at"],expires_at=row["expires_at"],members=rows)


def snapshot(db,s,workspace,parent):
    """Internal metadata snapshot, not read authority; caller must confirm later."""
    item=inp.current(db,s,workspace)
    require(item and item["kind"]=="folder" and item["id"]==parent,"Select the exact folder again.")
    row=inp._row(db,s)
    require(row and row["selection_id"]==parent and row["workspace"]==workspace,"Selection changed.")
    return _read(db,s,row)


def public(data):
    return dict(parent=data["parent"],revision=data["revision"],thread=data["thread"],workspace=data["workspace"],
                expires_at=data["expires_at"],metadata_only=True,
                members=[dict(id=r["id"],name=Path(r["path"]).name,
                              size_bytes=json.loads(r["identity"])["size"],
                              modified_at=json.loads(r["identity"])["mtime_ns"]/1e9,
                              metadata_only=True) for r in data["members"]])


def state(db,s,workspace,selected=None):
    if not selected or selected["kind"]!="folder":return None
    try:return public(snapshot(db,s,workspace,selected["id"]))
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):return None


def choose_native(workspace,folder):
    """Native explicit metadata selection; no HTTP-supplied path or read."""
    import tkinter as tk
    from tkinter import filedialog,messagebox
    parent=tk.Tk();parent.withdraw()
    try:
        parent.attributes("-topmost",True)
        values=filedialog.askopenfilenames(parent=parent,initialdir=str(folder),
                    title="Choose direct files in this selected folder",
                    filetypes=[("Text and CSV","*.txt *.md *.csv")])
        if not values:return None
        require(type(values) in (tuple,list) and 1<=len(values)<=MAX_FILES,"Choose up to eight files.")
        choices=tuple(inp.Choice(str(Path(v)),member_identity(v,folder)) for v in values)
        validate_rows([dict(id=uuid.uuid4().hex,path=v.path,identity=json.dumps(v.identity)) for v in choices],folder)
        message="Select these files as metadata-only members in "+workspace+"?\n"+"\n".join(v.path for v in choices)
        message+="\nNo content read, upload, command, job, or new permissions. Later reads need separate approval."
        if not messagebox.askyesno("Local file members",message,parent=parent,default="no"):return None
        require(all(member_identity(v.path,folder)==v.identity for v in choices),"A file changed before approval.")
        return choices
    finally:parent.destroy()


def manage(s,db,d):
    op=d.get("op");workspace=d.get("workspace");thread=d.get("thread");parent=d.get("folder_selection_id")
    required={"op","thread","workspace","folder_selection_id"}
    if op!="input-members":required.add("expected_revision")
    if op=="input-remove-member":required.add("member_id")
    if (op not in OPS or set(d)!=required or thread!=s.thread or type(thread) is not str or not inp.THREAD.fullmatch(thread)
        or type(workspace) is not str or type(parent) is not str or not inp.ID.fullmatch(parent)):
        raise ValueError("Use exact current folder-member controls.")
    try:
        data=snapshot(db,s,workspace,parent)
        if op=="input-members":return dict(status="current",member_set=public(data))
        require(not s.inspection,"Inspection only.")
        revision=d["expected_revision"]
        require(type(revision) is int and revision==data["revision"],"Member set changed. Refresh.")
        added=[]
        if op=="input-add-members":
            require(discovery.PICKER.acquire(False),"Finish the active native chooser.")
            try:
                row=inp._row(db,s)
                require(row is not None and row["selection_id"]==parent and row["workspace"]==workspace
                        and _read(db,s,row)==data,"Folder or member set changed before chooser.")
                choices=choose_native(workspace,Path(data["parent_path"]))
            finally:discovery.PICKER.release()
            if choices is None:return dict(status="cancelled",member_set=public(snapshot(db,s,workspace,parent)))
            require(type(choices) is tuple and 1<=len(choices)<=MAX_FILES and all(type(v) is inp.Choice for v in choices),
                    "Invalid native member selection.")
            for v in choices:
                added.append(dict(id=uuid.uuid4().hex,path=v.path,identity=json.dumps(v.identity,sort_keys=True)))
        else:
            require(type(d["member_id"]) is str and inp.ID.fullmatch(d["member_id"]) and
                    d["member_id"] in {r["id"] for r in data["members"]},"Member already removed or foreign.")
        # Compare entire trusted snapshot again under a write lock. No path,
        # identity, source grant, contents or revision supplied by the client.
        with db:
            db.execute("begin immediate")
            row=inp._row(db,s)
            require(row is not None and row["selection_id"]==parent,"Folder selection changed.")
            fresh=_read(db,s,row)
            require(fresh==data,"Member set changed. Refresh.")
            new=(data["members"]+added if added else [r for r in data["members"] if r["id"]!=d["member_id"]])
            validate_rows(new,check_parent(s,row))
            db.execute("insert or ignore into selected_member_sets values(?,0)",(parent,))
            require(db.execute("update selected_member_sets set revision=revision+1 where parent=? and revision=?",
                               (parent,revision)).rowcount==1,"Member set changed. Refresh.")
            if added:
                db.executemany("insert into selected_members values(?,?,?,?)",
                               [(parent,r["id"],r["path"],r["identity"]) for r in added])
            else:
                require(db.execute("delete from selected_members where parent=? and id=?",(parent,d["member_id"])).rowcount==1,
                        "Member set changed. Refresh.")
            result=_read(db,s,row)
            require(result["revision"]==revision+1 and result["members"]==new,"Member state changed.")
        return dict(status="added" if added else "removed",member_set=public(result))
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError,sqlite3.Error):
        return dict(status="held",member_set=None,reason="Check the exact current folder, member set and metadata. No contents were read.")
