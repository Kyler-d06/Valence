"""Execution boundary for trusted adapters. The child blocks on stdin until contained."""
import ctypes, json, os, signal, subprocess, sys, time
from contextlib import contextmanager, closing
from pathlib import Path
import resources, threading
PROBE=threading.Lock()
HERE=Path(__file__).resolve().parent

def spaces(root):
    config=destination(root,Path(root)/"workspaces.json")
    extra=json.loads(config.read_bytes()) if config.is_file() else {}
    return {**extra,"Agentic System":str(HERE.parents[1])}

def grant_revision(root,plan):
    import hashlib
    # Built-in scope never inherits the lifetime of another workspace's grant.
    external=False
    for task in plan["tasks"]:
        p=task["params"]
        if "revision" not in p:continue
        target=Path(p["repo"]) if "repo" in p else Path(p["path"]).parents[len(Path(p["name"]).parts)-1]
        external|=target!=HERE.parents[1]
    if not external:return "built-in-v1"
    config=destination(root,Path(root)/"workspaces.json")
    if not config.is_file():raise ValueError("Workspace grant expired")
    info=config.stat()
    return hashlib.sha256(config.read_bytes()+str((info.st_ino,info.st_mtime_ns)).encode()).hexdigest()

def authorize(root,plan,fast=False):
    from compiler_repair import git
    if "grant_revision" in plan and grant_revision(root,plan)!=plan["grant_revision"]:
        raise ValueError("Workspace grant revision changed")
    grants=set(spaces(root).values())
    if "scan_ticket" in plan:
        import re
        token=plan["scan_ticket"]
        if plan["name"]!="compiler-repair" or not re.fullmatch("[a-f0-9]{32}",token):raise ValueError("Invalid grant")
        ticket=destination(root,root/("scan-"+token+".json"))
        if ticket.is_file():
            approved=json.loads(ticket.read_bytes())
            if time.time()<approved["expires"]:grants.add(approved["repo"])
    checked=set()
    for t in plan["tasks"]:
        p=t["params"]
        if "revision" not in p:continue
        if "repo" in p:
            repo=Path(p["repo"])
        else:
            path=Path(p["path"])
            name=Path(p["name"])
            if name.is_absolute() or ".." in name.parts:raise ValueError("Invalid path")
            repo=path.parents[len(name.parts)-1]
            if repo/name!=path:raise ValueError("Workspace mismatch")
        if str(repo) not in grants or str(repo).startswith("\\\\") or repo.resolve(strict=True)!=repo:
            raise ValueError("Workspace grant expired")
        if "path" in p and path.resolve(strict=True)!=path:raise ValueError("Redirected input")
        if fast or (repo,p["revision"]) in checked:continue
        checked.add((repo,p["revision"]))
        top,head=git(repo,"rev-parse","--show-toplevel","HEAD").decode().splitlines()
        if Path(top)!=repo:
            raise ValueError("Workspace root changed")
        if head!=p["revision"]:raise ValueError("Workspace revision changed")

def destination(root,path):
    root=Path(root).absolute()
    if (".." in path.parts or path.resolve()!=path.absolute() or not path.resolve().is_relative_to(root)
        or any(p.is_junction() or p.is_symlink() for p in (path,*path.parents) if p.is_relative_to(root))):
        raise ValueError("Redirected output")
    return path

@contextmanager
def contained(proc,gpu,single=False):
    # Native Job Object closes on supervisor death too. Children inherit membership.
    handle=None
    try:
        if os.name=="nt":
            k=ctypes.WinDLL("kernel32",use_last_error=True)
            ptr=ctypes.c_void_p
            k.CreateJobObjectW.restype=ptr
            handle=ptr(k.CreateJobObjectW(None,None))
            def checked(ok):
                if not ok:raise ctypes.WinError(ctypes.get_last_error())
            checked(handle.value)
            if ctypes.sizeof(ptr)!=8:raise RuntimeError("Requires x64")
            # JOBOBJECT_EXTENDED_LIMIT_INFORMATION on Windows x64.
            info=ctypes.create_string_buffer(144)
            ctypes.c_uint32.from_buffer(info,16).value=0x2000 | (0 if gpu else 0x200)
            ctypes.c_uint64.from_buffer(info,120).value=1024**3
            if single:
                ctypes.c_uint32.from_buffer(info,16).value|=8
                ctypes.c_uint32.from_buffer(info,40).value=1
            checked(k.SetInformationJobObject(handle,9,info,len(info)))
            rate=(ctypes.c_uint32*2)(5,6500)
            checked(k.SetInformationJobObject(handle,15,rate,8))
            checked(k.AssignProcessToJobObject(handle,ptr(int(proc._handle))))
        yield handle
    finally:
        if handle:k.CloseHandle(handle)
        if os.name!="nt":
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        if proc.poll() is None:proc.kill()
        proc.wait(timeout=5)

@contextmanager
def watchdog(proc,handle,end):
    def terminate():
        if os.name=="nt":
            ctypes.WinDLL("kernel32").TerminateJobObject(handle,124)
        else:
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
    timer=threading.Timer(max(0,end-time.monotonic()),terminate)
    timer.start()
    try:yield
    finally:
        timer.cancel()
        timer.join()

def supervise(args,payload,deadline,watch=lambda:None,gpu=False):
    end=time.monotonic()+deadline-time.time()
    if end<=time.monotonic():raise TimeoutError("Deadline expired")
    watch()
    with subprocess.Popen(args,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
            cwd=HERE,start_new_session=os.name!="nt",creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)) as p,contained(p,gpu) as handle,watchdog(p,handle,end):
        while True:
            left=min(end-time.monotonic(),deadline-time.time())
            if left<=0:raise TimeoutError("Worker deadline exceeded")
            try:
                out,err=p.communicate(payload,timeout=min(.20,left))
                break
            except subprocess.TimeoutExpired:
                payload=None
                watch()
        if time.monotonic()>=end or p.returncode==124:raise TimeoutError("Late worker")
        if p.returncode:raise RuntimeError(err.decode(errors="replace")[-320:] or f"Worker exit {p.returncode}")
        return out

def invoke(s,j,step,deadline,mode="run"):
    with closing(s.connect()) as db:
        row,_=s.read(db,j)
        plan=json.loads(row["plan"])
        leased=any(t["id"]==step and t["capability"].startswith("ops.") for t in plan["tasks"])
        def watch():
            if leased:
                with db:
                    db.execute("update ops_claims set heartbeat=? where job=? and step=? and number=(select max(number) from ops_claims where job=? and step=?)",
                               (time.time(),j,step,j,step))
            if mode=="run":
                status=db.execute("select state,revision from jobs where id=?",(j,)).fetchone()
                if tuple(status)!=(row["state"],row["revision"]) or status[0]!="queued":
                    raise InterruptedError("Control changed")
                if row["priority"]<50 and db.execute("select 1 from jobs where state='queued' and priority>=50").fetchone():
                    raise InterruptedError("Foreground requested")
                import capacity
                with PROBE:capacity.admit(s.root,background=row["priority"]<50)
            if s.scoped:authorize(s.root,plan,fast=True)
        payload=json.dumps([str(s.root),j,step,mode,s.scoped,deadline]).encode()
        result=json.loads(supervise([sys.executable,"-B",str(Path(__file__).resolve())],payload,
            deadline,watch,plan.get("model","CPU")!="CPU"))
        watch()
        if result[0]=="invalid":raise ValueError(result[2])
        if result[0]=="pressure":raise resources.Occupied(result[2])
        return result

def worker():
    root,j,name,mode,scoped,deadline=json.load(sys.stdin)
    import campaign as c
    s=c.coordinator(root)
    s.scoped=scoped
    s.child=True
    with closing(s.connect()) as db:
        row,runs=s.read(db,j)
        plan,out,counts,_=s.audit(row,runs,mode=="audit")
        if mode=="audit":return ["verified",{},""]
        t=next(t for t in plan["tasks"] if t["id"]==name)
        ctx=s.context(j,t,out,counts.get(name,0))
        def guard():
            if time.time()>=deadline:raise TimeoutError("Deadline expired")
            if s.scoped:authorize(s.root,plan)
            if tuple(db.execute("select state,revision from jobs where id=?",(j,)).fetchone())!=("queued",row["revision"]):
                raise InterruptedError("Revoked")
            destination(s.root,s.root/"artifacts"/j)
        guard()
        ctx["guard"]=guard
        return s.run_step(t,ctx)

if __name__=="__main__":
    try:result=worker()
    except ValueError as exc:result=["invalid",{},str(exc)]
    except resources.Occupied as exc:result=["pressure",{},str(exc)]
    print(json.dumps(result,allow_nan=False))
