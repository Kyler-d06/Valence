"""Matched, supervised development and transfer checks. Only the reviewer opens private rows."""
from pathlib import Path
import ast,json,subprocess,sys,time,uuid,statistics,threading
import capacity as cc,boundary,repository as repo,mission_review as review
ENGINE=Path(repo.__file__).with_name("table_search.py")

def request(i):
    public=review.source(i,"public")
    examples=public["examples"]
    tasks=[]
    for path,field in (("pkg/core.py",0),("pkg/bill.py",1)):
        source=public["files"][path]
        args=[a.arg for a in ast.parse(source).body[0].args.args]
        rows=[dict(args=inputs[:3] if not field else [values[0],*inputs[1:]],expected=values[field])
            for inputs,values in examples]
        tasks.append(dict(path=path,source=source,args=args,examples=rows))
    return tasks

def candidate(tasks,extended,deadline,watch=lambda:None):
    data=json.dumps(dict(targets=tasks,extended=extended,limit=60000)).encode()
    return json.loads(boundary.supervise([sys.executable,"-B",str(ENGINE)],data,deadline,watch))

def dispatch(i,mode,guard=lambda:None):
    before=review.snapshot(i)
    tasks=request(i)
    attempts=[]
    seen=set()
    deadline=time.time()+28
    for extended in (False,True) if mode=="repair" else (mode=="expanded",):
        guard()
        stamp=time.monotonic()
        item=dict(extended=extended)
        attempts.append(item)
        try:
            result=candidate(tasks,extended,deadline,guard)
            if "error" in result:raise ValueError(result["error"])
            changes=result["changes"]
            after={**before,**{k:v["source"].encode() for k,v in changes.items()}}
            h=review.tree_hash(after)
            if h in seen:raise ValueError("No progress")
            seen.add(h)
            item.update(candidate=h,expressions=sum(r["expressions"] for r in changes.values()))
            review.audit(i,after,False)
            patch=repo.worktree(before,after,guard)
            if not patch:raise ValueError("Empty patch")
            return patch,attempts
        except ValueError as exc:item["failure"]=str(exc)[:120]
        finally:item["seconds"]=time.monotonic()-stamp
    return b"",attempts

def one(i,mode):
    patch,attempts=dispatch(i,mode)
    return dict(patch=patch.hex(),attempts=attempts)

def run():
    root=cc.HERE/"var"/("mission-benchmark-"+uuid.uuid4().hex[:8])
    root.mkdir()
    print(root,flush=True)
    start=time.monotonic()
    records=[]
    samples=[]
    stop=threading.Event()
    def sample():
        while not stop.is_set():
            samples.append(dict(t=time.time(),**cc.meters(root)))
            stop.wait(2)
    thread=threading.Thread(target=sample,daemon=True)
    thread.start()
    modes=["legacy","expanded","repair"]
    for i in range(30):
        for mode in modes[i%3:]+modes[:i%3]:
            r=dict(task=i,arm=mode,accepted=False,proposed=False,claims=False,attempts=[])
            t=time.monotonic()
            try:
                cc.admit(root)
                out=json.loads(boundary.supervise([sys.executable,"-B",str(Path(__file__).resolve()),"worker"],
                    json.dumps([i,mode]).encode(),time.time()+30))
                patch=bytes.fromhex(out["patch"])
                r.update(attempts=out["attempts"],proposed=bool(patch))
                if patch:
                    (root/f"{i}-{mode}.patch").write_bytes(patch)
                    check=review.replay(i,patch)
                    r.update(claims=True,proof=check)
                    r["accepted"]=review.replay(i,(root/f"{i}-{mode}.patch").read_bytes())==check
            except Exception as exc:r["held"]=str(exc)[-180:]
            r.update(seconds=time.monotonic()-t,false_ready=r["claims"] and not r["accepted"])
            records.append(r)
            with (root/"attempts.jsonl").open("a") as f:f.write(json.dumps(r)+"\n")
        print(i,[(r["arm"],r["accepted"]) for r in records[-3:]],flush=True)
    stop.set()
    thread.join()
    result=dict(frozen=review.PIN,elapsed=time.monotonic()-start,rows=records,
        pins={p.name:review.sha(p.read_bytes()) for p in [ENGINE,Path(__file__),Path(review.__file__),Path(repo.__file__)]},
        model_calls=0,tokens=0,human_rescues=0,summary={},min_free_mib={k:min(x[k] for x in samples if x[k]!=None) for k in ("ram","disk","vram")})
    for m in modes:
        rows=[r for r in records if r["arm"]==m]
        times=sorted(r["seconds"] for r in rows)
        n=sum(r["accepted"] for r in rows)
        base={r["task"] for r in records if r["arm"]=="legacy" and r["accepted"]}
        result["summary"][m]=dict(accepted=n,assigned=len(rows),seconds=sum(times),
            p50=statistics.median(times),p95=times[28],per_hour=n*3600/sum(times),
            false_ready=sum(r["false_ready"] for r in rows),wrong_proposals=sum(r["proposed"] and not r["accepted"] for r in rows),
            regressions=sum(r["task"] in base and not r["accepted"] for r in rows),
            candidate_calls=sum(len(r["attempts"]) for r in rows))
    (root/"samples.json").write_text(json.dumps(samples))
    (root/"score.json").write_text(json.dumps(result,indent=2))
    print(result["summary"])
if __name__ == "__main__":
    raise SystemExit("This optional historical/automated entry point is not admitted in the public source distribution. Start the local Command Center instead.")
