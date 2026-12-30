"""Verify a single constants replacement by replaying unified hunks in memory."""

# A new preview cannot silently repin code changed since module import.
from hashlib import sha256 as _constants_sha256
from pathlib import Path as _ConstantsPath
try:
    _constants_load_sha=_constants_sha256(_ConstantsPath(__file__).read_bytes()).hexdigest()
except OSError:
    _constants_load_sha=None

import ast
from hashlib import sha256
import re


def require(ok):
    if not ok:raise ValueError("Constants preview failed independent byte or syntax verification.")


def assignments(raw):
    # Reject comments (including encoding directives), expressions and all other
    # Python syntax before passing the bounded ASCII text to the AST parser.
    lines=raw.splitlines(keepends=True)
    require(1<=len(lines)<=128 and all(re.fullmatch(
        rb"[A-Z][A-Z0-9_]{0,47} = (?:0|[1-9][0-9]{0,8})\r?\n",line) for line in lines))
    require(len({line.endswith(b"\r\n") for line in lines})==1)
    tree=ast.parse(raw.decode("ascii"),mode="exec")
    require(len(tree.body)==len(lines))
    entries={}
    for i,node in enumerate(tree.body,1):
        require(type(node) is ast.Assign and node.lineno==node.end_lineno==i and len(node.targets)==1
                and type(node.targets[0]) is ast.Name and type(node.value) is ast.Constant
                and type(node.value.value) is int and node.targets[0].id not in entries)
        entries[node.targets[0].id]=(i,node.value.value)
    return entries


def replay(name,source,patch,line):
    """Consume exactly one full-context replacement hunk with no fuzz."""
    require(type(patch) is str and patch.isascii() and len(patch)<=2048)
    rows=patch.encode("ascii").splitlines(keepends=True)
    require(len(rows)>=5 and rows[:2]==[b"--- a/"+name.encode()+b"\n",b"+++ b/"+name.encode()+b"\n"])
    src=source.splitlines(keepends=True)
    start=max(0,line-4)
    end=min(len(src),line+3)
    span=str(start+1)+(","+str(end-start) if end-start>1 else "")
    require(rows[2]==f"@@ -{span} +{span} @@\n".encode())
    cursor=start
    output=src[:start]
    changes=[]
    for row in rows[3:]:
        tag=row[:1]
        require(tag in (b" ",b"-",b"+") and row.endswith(b"\n"))
        if tag!=b" ":
            changes.append((tag,cursor))
        if tag!=b"+":
            require(cursor<end and row[1:]==src[cursor])
            cursor+=1
        if tag!=b"-":output.append(row[1:])
    require(cursor==end and changes==[(b"-",line-1),(b"+",line)])
    return b"".join(output+src[end:])


def verify(path,raw,slots,result,allowed):
    require(set(result)=={"plan","dependencies","applied","candidate_sha256","acceptance","diff","rollback"}
            and result["applied"] is False and result["dependencies"]==[])
    entries=assignments(raw)
    require(all(allowed(name) for name in entries))
    key=slots["name"]
    require(key in entries)
    index,old=entries[key]
    new=int(slots["new"])
    require(old==int(slots["old"]) and new!=old and new==int(slots["expected"]))
    lines=raw.splitlines(keepends=True)
    ending=b"\r\n" if lines[index-1].endswith(b"\r\n") else b"\n"
    lines[index-1]=f"{key} = {new}".encode("ascii")+ending
    candidate=replay(path.name,raw,result["diff"],index)
    require(candidate==b"".join(lines) and sha256(candidate).hexdigest()==result["candidate_sha256"])
    require(assignments(candidate)==dict(entries,**{key:(index,new)})
            and replay(path.name,candidate,result["rollback"],index)==raw)
    acceptance=result["acceptance"]
    require(type(acceptance) is dict and all(type(n) is int for n in acceptance.values())
            and acceptance==dict(expected=new,actual=new,unchanged=len(lines)-1)
            and result["plan"]==f"Replace only {key} in an isolated memory copy")
    return dict(method="Independent AST and exact forward/reverse byte replay",changed_line=index,
                matched=True,reverse_exact=True,unchanged=len(lines)-1,line_ending="CRLF" if ending==b"\r\n" else "LF",
                diff_sha256=sha256(result["diff"].encode()).hexdigest(),
                rollback_sha256=sha256(result["rollback"].encode()).hexdigest())
