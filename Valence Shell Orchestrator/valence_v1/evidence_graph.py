"""Indexed Markdown and source-bound evidence. Observations never become grants."""
import json, sqlite3, re, hashlib
from contextlib import closing
from pathlib import Path
from capacity import BASE
from goal_engine import sha, digest

SCHEMA="""
create table if not exists notes(path primary key, hash, body);
create virtual table if not exists words using fts5(path UNINDEXED, body);
create table if not exists facts(id primary key, kind, topic, body, status, pins);
create table if not exists edges(src,relation,dst,primary key(src,relation,dst));
create index if not exists reverse_edge on edges(dst);
create index if not exists topics on facts(topic);
"""
def index(db,folder=BASE/"Knowledge"):
    current={str(p):p for p in [*folder.glob("*.md"),*(folder/"Autonomy").glob("*.md")] if p.resolve()==p.absolute() and not p.is_symlink() and p.stat().st_size<=512000}
    known=dict(db.execute("select path,hash from notes"))
    with db:
        for name in known.keys()|current.keys():
            h=sha(current[name]) if name in current else None
            if known.get(name)==h:continue
            db.execute("delete from notes where path=?",(name,))
            db.execute("delete from words where path=?",(name,))
            if h:
                body=current[name].read_text(encoding="utf-8-sig",errors="replace")
                if sha(current[name])!=h:raise ValueError("Note changed during indexing")
                db.execute("insert into notes values(?,?,?)",(name,h,body))
                db.execute("insert into words values(?,?)",(name,body))

# Verified retrieval must not trust the mutable UI index. This bounded roster
# also feeds the scheduler's job pins, so additions/deletions revoke old jobs.
def snapshot_paths(folder):
    folder=Path(folder).absolute()
    def plain(p):
        return p.resolve()==p.absolute() and not p.is_symlink() and not getattr(p,"is_junction",lambda:False)()
    if not folder.is_dir() or not plain(folder):
        raise ValueError("Missing or redirected Knowledge root")
    sub=folder/"Autonomy"
    if sub.exists() and (not sub.is_dir() or not plain(sub)):
        raise ValueError("Redirected Autonomy root")
    paths=sorted((p for p in [*folder.glob("*.md"),*sub.glob("*.md")] if p.is_file() and plain(p)
                  and p.stat().st_size<=512000),key=lambda p:p.relative_to(folder).as_posix())
    if len(paths)>256 or sum(p.stat().st_size for p in paths)>8_000_000:
        raise ValueError("Knowledge snapshot budget")
    return paths


def fresh_search(folder,query):
    """Read authored bytes, rank a disposable FTS5 index, and confirm the same roster/bytes."""
    folder=Path(folder).absolute()
    paths=snapshot_paths(folder)
    pins={}
    rows=[]
    total=0
    for p in paths:
        if p.resolve()!=p or p.is_symlink() or getattr(p,"is_junction",lambda:False)():
            raise ValueError("Redirected Knowledge source")
        with p.open("rb") as stream:
            raw=stream.read(512001)
        total+=len(raw)
        if len(raw)>512000 or total>8_000_000:
            raise ValueError("Knowledge snapshot budget")
        h=hashlib.sha256(raw).hexdigest()
        pins[str(p)]=h
        rows.append((p.relative_to(folder).as_posix(),h,raw.decode("utf-8-sig",errors="replace")))
    terms=re.findall(r"\w{3,}",query)[:8]
    result=[]
    if terms:
        expr=" OR ".join('"'+t+'"' for t in terms)
        with closing(sqlite3.connect(":memory:")) as db:
            db.executescript("create table notes(path primary key,hash); create virtual table words using fts5(path UNINDEXED,body);")
            db.executemany("insert into notes values(?,?)",[(name,h) for name,h,_ in rows])
            db.executemany("insert into words values(?,?)",[(name,body) for name,_,body in rows])
            result=[dict(note=name,sha=h,excerpt=excerpt,status="historical")
                    for name,h,excerpt in db.execute(
                    """select words.path,hash,snippet(words,1,'[',']','…',26)
                    from words join notes on words.path=notes.path where words match ? and words.path<>?
                    order by rank,words.path collate binary limit 6""",(expr,"Autonomous Infrastructure.md"))]
    if paths!=snapshot_paths(folder):
        raise ValueError("Knowledge snapshot changed")
    for p in paths:
        if p.resolve()!=p or p.is_symlink() or getattr(p,"is_junction",lambda:False)():
            raise ValueError("Redirected Knowledge source")
        with p.open("rb") as stream:
            raw=stream.read(512001)
        if len(raw)>512000 or hashlib.sha256(raw).hexdigest()!=pins[str(p)]:
            raise ValueError("Knowledge snapshot changed")
    if paths!=snapshot_paths(folder):
        raise ValueError("Knowledge snapshot changed")
    return result,pins


def search(db,query):
    terms=re.findall(r"\w{3,}",query)[:8]
    if not terms:return []
    expr=" OR ".join('"'+t+'"' for t in terms)
    return [dict(note=("Autonomy/" if Path(p).parent.name=="Autonomy" else "")+Path(p).name,sha=h,excerpt=x,status="historical")
        for p,h,x in db.execute("""select words.path,hash,snippet(words,1,'[',']','…',26)
        from words join notes on words.path=notes.path where words match ? order by rank,words.path collate binary limit 6""",(expr,))
        if Path(p).is_file() and sha(Path(p))==h]

def record(db,kind,topic,body,status,pins,parents=()):
    if status=="verified" and not pins: raise ValueError("Missing evidence")
    key=digest([kind,topic,body,status,pins,list(parents)])
    db.execute("insert or ignore into facts values(?,?,?,?,?,?)",
        (key,kind,topic,json.dumps(body),status,json.dumps(pins)))
    for parent in parents:
        db.execute("insert or ignore into edges values(?,?,?)",(key,"depends",parent))
    if status in ("verified","regressed"):
        db.execute("""insert or ignore into edges select ?,'conflicts',id from facts
            where topic=? and status=?""",(key,topic,"regressed" if status=="verified" else "verified"))
    return key

def current(db,key):
    rows=db.execute("""with recursive chain(id) as (select ? union select dst from edges
        join chain on src=chain.id where relation='depends')
        select pins from chain left join facts using(id)""",(key,))
    try:
        return all(pins is not None and all(sha(Path(p))==h for p,h in json.loads(pins).items())
                   for pins, in rows)
    except OSError:return False

def browse(db,term=""):
    rows=db.execute("""select id,kind,topic,status,body from facts where topic like ? or body like ?
        order by rowid desc limit 30""",("%"+term+"%","%"+term+"%"))
    return [dict(id=i,kind=k,topic=t,status=s if current(db,i) else "stale",
                 summary=b[:420],links=[tuple(x) for x in db.execute("select relation,dst from edges where src=?",(i,))])
            for i,k,t,s,b in rows]
