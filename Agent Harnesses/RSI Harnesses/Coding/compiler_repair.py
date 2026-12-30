"""Scoped source transformations. Never evaluate target expressions."""
import io,tokenize,re,subprocess,tempfile,os
from pathlib import Path

def literal_edit(token,mode):
    parts=re.fullmatch(r"(?is)([bu]*?)(\"\"\"|'''|\"|')(.*)\2",token)
    if not parts:return token
    prefix,q,body=parts.groups()
    if mode=="raw":
        return prefix.replace("u","").replace("U","")+"r"+q+body+q
    allowed=set("abfnrtv\\'\"01234567x\n\r")
    if "b" not in prefix.lower():allowed.update("uUN")
    def slash(m):
        c=m.group(0)[1]
        return m.group(0) if c in allowed else "\\"+m.group(0)
    return prefix+q+re.sub(r"\\.",slash,body,flags=re.S)+q

def transform(data,issues,mode):
    if mode not in ("raw","selective"):raise ValueError("Unknown strategy")
    lines={n for n,k,msg in issues if "invalid escape" in msg}
    code=data.decode("utf-8-sig")
    offsets=[0]
    for line in code.splitlines(True):offsets.append(offsets[-1]+len(line))
    changes=[]
    for t in tokenize.generate_tokens(io.StringIO(code).readline):
        if t.type!=tokenize.STRING or "\\" not in t.string:continue
        if not any(t.start[0]<=n<=t.end[0] for n in lines):continue
        replace=literal_edit(t.string,mode)
        changes.append((offsets[t.start[0]-1]+t.start[1],offsets[t.end[0]-1]+t.end[1],replace))
    for s,e,new in reversed(changes):code=code[:s]+new+code[e:]
    return (b"\xef\xbb\xbf" if data.startswith(b"\xef\xbb\xbf") else b"")+code.encode()

def git(root,*args):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1",GIT_CONFIG_GLOBAL=os.devnull,GIT_TERMINAL_PROMPT="0",GIT_NO_LAZY_FETCH="1")
    return subprocess.run(["git","-c","core.hooksPath="+os.devnull,"-c","core.autocrlf=false",
        "-c","core.fsmonitor=false","--no-pager",*args],cwd=root,env=env,timeout=15,check=True,
        capture_output=True,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout

def propose(data,issues,mode):
    # New Git DB containing only the pinned file. Never check out repo hooks or filters.
    with tempfile.TemporaryDirectory(prefix="valence-") as td:
        src=Path(td)/"seed"
        src.mkdir()
        tree=Path(td)/"candidate"
        git(src,"init","-q")
        (src/"subject.py").write_bytes(data)
        git(src,"add","--","subject.py")
        git(src,"-c","user.name=Valence","-c","user.email=local@invalid","commit","-qm","Pinned input")
        rev=git(src,"rev-parse","HEAD").strip().decode()
        git(src,"worktree","add","--quiet","--detach",str(tree),rev)
        target=tree/"subject.py"
        if target.read_bytes()!=data:raise ValueError("Checkout drift")
        target.write_bytes(transform(data,issues,mode))
        changed=git(tree,"diff","--name-only").splitlines()
        if changed not in ([],[b"subject.py"]):raise ValueError("Edit outside scope")
        return target.read_bytes(),rev
