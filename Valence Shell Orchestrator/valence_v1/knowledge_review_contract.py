"""Pure finite typed knowledge review contract; metadata only, never a grant."""
import re

# Own source identity sampled on module load; never refreshed by a knowledge request.
from hashlib import sha256 as _knowledge_sha256
from pathlib import Path as _KnowledgePath
try:
    _knowledge_load_sha = _knowledge_sha256(_KnowledgePath(__file__).read_bytes()).hexdigest()
except OSError:
    _knowledge_load_sha = None


SCHEMA="selected-knowledge/1"
PREFIX="knowledge selected sources"


def require(ok,msg):
    if not ok:raise ValueError(msg)


def parse(raw,member_names):
    require(type(raw) is str and 1<=len(raw)<=500 and raw.isprintable(),"Use one bounded typed knowledge request.")
    require(type(member_names) in (list,tuple) and 1<=len(member_names)<=8,"Choose one to eight exact member names.")
    require(all(type(n) is str and 1<=len(n)<=180 and n.isprintable() and n.strip()==n
                and not n.startswith(".") and not n.endswith(".") and not re.search(r'[\\/:*?"<>|]',n)
                and n.casefold().endswith((".txt",".md")) for n in member_names)
            and len({n.casefold() for n in member_names})==len(member_names),
            "Use distinct direct text or Markdown member names.")
    m=re.fullmatch(r'knowledge selected sources ([1-8](?:,[1-8]){0,7}) (.+)',raw)
    require(m,"Specify exact selected chip order and one typed knowledge operation.")
    order=[int(x) for x in m[1].split(",")]
    require(sorted(order)==list(range(1,len(member_names)+1)),
            "Use every current selected member exactly once, in requested order.")
    tail=m[2];term=None;governing=None
    if operation:=re.fullmatch(r'(literal|whole-word|field) "([^"]{1,100})"',tail):
        op=operation[1];term=operation[2]
    elif operation:=re.fullmatch(r'compare field "([^"]{1,100})" governing ([1-8]|none)',tail):
        op="compare-field";term=operation[1]
        governing=None if operation[2]=="none" else int(operation[2])
    elif operation:=re.fullmatch(r'compare lines governing ([1-8]|none)',tail):
        op="compare-lines";governing=None if operation[1]=="none" else int(operation[1])
    elif tail=="review SOP steps":op="review-sop"
    else:raise ValueError("Unsupported knowledge operation or extra qualifier.")
    if term is not None:
        require(term.strip() and term.isprintable(),"Supply a nonempty printable quoted term.")
        if op=="whole-word":
            require(all(c.isalnum() or c=="_" for c in term),"Whole-word requires exactly one word token.")
        if op in ("field","compare-field"):
            require(term.strip()==term and ":" not in term,"Specify an exact field label without colon.")
    if op.startswith("compare-"):
        require(len(order)==2 and (governing is None or governing in order),
                "Compare exactly two ordered versions; indicate governing selected ordinal or none.")
    if op=="review-sop":require(len(order)==1,"Review numbered steps from exactly one selected source.")
    return dict(schema=SCHEMA,original=raw,operation=op,term=term,governing=governing,
                sources=[dict(ordinal=n,name=member_names[n-1]) for n in order],
                authority=False,execution=False)
