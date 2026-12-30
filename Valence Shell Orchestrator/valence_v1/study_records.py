"""Bounded selected-source records for the Mission Compiler review path."""

# Pin the loaded implementation for guided CSV reviews, never on first use.
from hashlib import sha256 as _study_sha256
from pathlib import Path as _StudyPath
try:
    _study_load_sha=_study_sha256(_StudyPath(__file__).read_bytes()).hexdigest()
except OSError:
    _study_load_sha=None

import csv
from decimal import Decimal, localcontext, Inexact
import operator
import re

from project_operations import require

FIELD=re.compile(r"[A-Za-z][A-Za-z0-9_]{0,39}")
NUMBER=re.compile(r"-?(?:0|[1-9][0-9]{0,11})(?:\.[0-9]{1,8})?")
COMPARE={"=":operator.eq,"!=":operator.ne,"<":operator.lt,">":operator.gt,"<=":operator.le,">=":operator.ge}


def records(name,raw):
    text=raw.decode("utf-8-sig")
    require(all(c.isprintable() or c in "\r\n" for c in text) and "\r" not in text.replace("\r\n",""),
            "Only printable UTF-8 and LF or CRLF are supported.")
    lines=text.splitlines()
    require(0<len(lines)<=2048 and max(map(len,lines))<=2048,"Empty source or line budget exceeded.")
    rows=[]
    if name.endswith(".csv"):
        # One physical line per record. Reject quoting rather than guess at
        # dialects, escaped separators or multiline values.
        require('"' not in text,"Use unquoted CSV with one record per line.")
        reader=csv.reader(lines,strict=True)
        fields=next(reader)
        require(len(set(fields))==len(fields),"Duplicate CSV header.")
        for i,values in enumerate(reader,2):
            require(len(values)==len(fields),"CSV width mismatch.")
            rows.append((dict(zip(fields,values)),[f"{name}:L{i}"]))
    else:
        data={}
        refs=[]
        for i,line in enumerate(lines+[""],1):
            if not line.strip():
                if data:rows.append((data,refs))
                data={};refs=[]
            elif name.endswith(".md") and line.startswith("# "):
                require(not data,"Separate records with a blank line.")
            else:
                key,sep,value=line.partition(":")
                require(sep and key not in data,"Expected unique Key: value lines separated into records by blank lines.")
                data[key]=value.strip()
                refs.append(f"{name}:L{i}")
    require(1<=len(rows)<=256,"Require 1-256 records in each source.")
    keys=set(rows[0][0])
    require(1<=len(keys)<=32 and all(FIELD.fullmatch(k) for k in keys)
            and len({k.lower() for k in keys})==len(keys),"Use distinct simple field names.")
    for data,_ in rows:
        require(set(data)==keys and all(v and v==v.strip() and len(v)<=256 for v in data.values()),
                "Missing field, whitespace or oversize value.")
    return rows


def number(value):
    require(NUMBER.fullmatch(value),"Expected a signed fixed-point decimal with at most 12 whole and 8 fractional digits.")
    return Decimal(value)


def join_rows(tables,spec,names):
    if not spec:return tables[0]
    keys=[spec["keys"][name] for name in names]
    indexes=[]
    for i,table in enumerate(tables):
        key=keys[i]
        idx={}
        for row,refs in table:
            require(key in row,"Join key missing.")
            value=row[key]
            if spec["type"]=="integer":
                # Integer is a declared decimal identity, not a text label.
                # Bound the original digit count (including zero padding);
                # only optional minus is supported, and negative zero is zero.
                require(re.fullmatch(r"-?[0-9]{1,12}",value),
                        "Integer join keys require 1-12 ASCII decimal digits, optionally preceded by minus; leading zeros normalize.")
                value=int(value,10)
            elif spec["type"]=="decimal":value=number(value)
            idx.setdefault(value,[]).append((row,refs))
        many=(i==0 and spec["cardinality"]=="many-to-one" or i==1 and spec["cardinality"]=="one-to-many")
        require(many or all(len(v)==1 for v in idx.values()),"Join cardinality mismatch.")
        require(not indexes or idx.keys()==indexes[0].keys(),"Unmatched keys. Supply complete matching records.")
        indexes.append(idx)
    result=[]
    for value in indexes[0]:
        combined=[({},[])]
        for idx in indexes:
            merged=[]
            for a,refs in combined:
                for b,more in idx[value]:
                    require(all(a[k]==b[k] for k in a.keys()&b.keys() if not (k==keys[0] and len(set(keys))==1)),"Conflicting values for the same field.")
                    merged.append((b|a,refs+more))
            combined=merged
        result.extend(combined)
    return result


def calculate(plan,files):
    tables=[records(n,files[n]) for n in plan["sources"]]
    rows=join_rows(tables,plan["join"],plan["sources"])
    m=plan["measure"]
    pred=plan["where"]
    groups={}
    citations={}
    with localcontext() as ctx:
        ctx.prec=64
        ctx.traps[Inexact]=True
        for row,refs in rows:
            def get(key):
                require(key in row,"Missing requested field "+key+".")
                return row[key]
            # The declared plan filters before aggregation. The filter
            # field is required/typed for every row, but measure arithmetic
            # applies only to the matching records (as in the referee).
            if pred:
                cast=number if pred["type"]=="decimal" else str
                if not COMPARE[pred["op"]](cast(get(pred["field"])),cast(pred["value"])):continue
            value=Decimal(1) if not m["left"] else number(get(m["left"]))
            if m["operator"]:
                rhs=number(get(m["right"]))
                value={"+":operator.add,"-":operator.sub,"*":operator.mul}[m["operator"]](value,rhs)
            group=get(m["group"]) if m["group"] else "total"
            groups.setdefault(group,[]).append(value)
            citations.setdefault(group,set()).update(refs)
        require(groups,"No matching rows. Check the filter.")
        values={}
        for group,terms in groups.items():
            method=m["function"]
            v={"count":sum,"sum":sum,"max":max,"min":min,"mean":sum}[method](terms)
            if method=="mean":
                try:v/=len(terms)
                except Inexact:raise ValueError("Mean is non-terminating. Request a sum and count separately.")
            values[group]=format(v.normalize(),"f") if v else "0"
    return dict(values=values,citations={k:sorted(v) for k,v in citations.items()})
