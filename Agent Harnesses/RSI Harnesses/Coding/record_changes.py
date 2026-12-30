"""Small data transformations. Never evaluate, import or invoke target source."""
import csv
import feature_records
import io
import json
import re
from collections import defaultdict
import operations_twin
import record_worksheet

FIELD = r"[A-Za-z][A-Za-z0-9_]{0,39}"
LABEL = r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}"

def require(ok, message):
    if not ok:
        raise ValueError(message)

def number(text):
    require(re.fullmatch("0|[1-9][0-9]{0,7}", text), "Use unsigned integers up to 8 digits")
    return int(text)

def pairs(parts):
    require(len(parts)==len(dict(parts)), "Duplicate JSON key")
    return dict(parts)

def read_json(text, records=False):
    try:
        obj=json.loads(text,object_pairs_hook=pairs)
    except RecursionError as exc:
        raise ValueError("Use flat JSON") from exc
    rows=obj if records else [obj]
    require(type(rows)==list and 0<len(rows)<=500, "Expected 1–500 records")
    for row in rows:
        require(type(row)==dict and 0<len(row)<=32, "Expected a flat object")
        for k,v in row.items():
            require(re.fullmatch(FIELD,k) and
                    ((type(v)==int and 0<=v<10**8) or
                     (type(v)==str and re.fullmatch(LABEL,v))),
                    "Use simple field names and nonnegative integer or plain label values")
    return obj

def table(text):
    rows=list(csv.reader(io.StringIO(text,newline=""),strict=True))
    require(2<=len(rows)<=501 and 2<=len(rows[0])<=16, "CSV needs a header and 1–500 rows")
    head=rows[0]
    require(len(set(head))==len(head) and all(re.fullmatch(FIELD,k) for k in head), "Invalid CSV header")
    require(all(len(row)==len(head) and all(re.fullmatch(LABEL,x) and x==x.strip() for x in row)
                for row in rows[1:]), "Invalid CSV width or unsafe cell")
    return head,[dict(zip(head,row)) for row in rows[1:]]

def stock_inputs(src,a,b):
    head,items=table(src[a])
    fields,usage=table(src[b])
    require(head==["item","on_hand","pack"] and fields==["item","daily"],"Use item,on_hand,pack and item,daily")
    demand={r["item"]:number(r["daily"]) for r in usage}
    keys={r["item"] for r in items}
    require(len(items)==len(keys)==len(usage) and keys==demand.keys() and len(keys)<=40,
            "Use 1–40 matching unique items")
    rows=[(r["item"],number(r["on_hand"]),demand[r["item"]],number(r["pack"])) for r in items]
    require(all(r[-1] for r in rows),"Use positive pack sizes")
    return rows

def preflight(spec,src):
    family=spec["family"]
    args=spec["parameters"]
    if family in feature_records.OPS:
        feature_records.transform(spec,src)
        return
    a,b=spec["inputs"]
    if family=="stock":
        require(1<=args[0]<=58,"Choose 1–58 lead days plus up to two days of delay")
        stock_inputs(src,a,b)
    elif family=="convert":
        rows=read_json(src[a],True)+read_json(src[b],True)
        require(all(row.keys()==rows[0].keys() for row in rows),"Use records with identical fields")
    elif family=="group":
        value,key=args
        head,_=table(src[a])
        require(key!=value and value in head and key in head and head==table(src[b])[0],
                "Use two equal headers with the requested distinct columns")
        for text in src.values():
            for row in table(text)[1]:
                number(row[value])
    elif family=="alias":
        key,new=args
        for text in src.values():
            for row in read_json(text,True):
                require(key in row and new not in row, "Missing original field or destination already present")
    elif family in ("cli","config"):
        key,old,new=args
        require(old!=new, "No change requested")
        if family=="cli":
            expected=('import argparse\nparser = argparse.ArgumentParser()\n'
                      f'parser.add_argument("--{key}", type=int, default={old})\n')
            require(src[a]==expected, "Use the isolated three-line argparse contract with the stated default")
        for name in ([b] if family=="cli" else [a,b]):
            require(read_json(src[name]).get(key)==old, "JSON baseline mismatch for "+name)
    else:
        raise ValueError("Unsupported record operation")

def transform(spec,src):
    preflight(spec,src)
    family=spec["family"]
    args=spec["parameters"]
    if family in feature_records.OPS:
        return feature_records.transform(spec,src)
    if family=="stock":
        start=stock_inputs(src,*spec["inputs"])
        lead=args[0]
        return dict(lead=lead,days={str(day):{
            option:[[item,*operations_twin.stock(initial,daily,pack,day,option)]
                    for item,initial,daily,pack in start] for option in ("none","exact","packs")}
            for day in range(lead,lead+3)})
    if family=="convert":
        rows=[row for path in spec["inputs"] for row in read_json(src[path],True)]
        fields=list(rows[0])
        return dict(columns=fields,rows=[[r[k] for k in fields] for r in rows])
    if family=="group":
        value,key=args
        totals=defaultdict(int)
        for text in src.values():
            for row in table(text)[1]:
                totals[row[key]]+=int(row[value])
        data=[[k,n] for k,n in sorted(totals.items()) if n or not spec["omit_zero"]]
        return dict(columns=[key,value],rows=data)
    files={}
    for name,text in src.items():
        if family=="alias":
            old,new=args
            obj=read_json(text,True)
            for row in obj:
                row[new]=row[old]
        else:
            key,old,new=args
            if name.endswith(".py"):
                files[name]=text.replace(f"default={old})",f"default={new})")
                continue
            obj=read_json(text)
            obj[key]=new
        files[name]=json.dumps(obj,indent=2)+"\n"
    return dict(files=files)

def render(spec,data):
    if spec["family"]=="stock":
        return {spec["outputs"][0]:record_worksheet.inventory(data)}
    if "files" in data:
        return data["files"]
    output=io.StringIO()
    csv.writer(output,lineterminator="\n").writerows([data["columns"],*data["rows"]])
    result={spec["outputs"][0]:output.getvalue()}
    if len(spec["outputs"])==2:
        result[spec["outputs"][1]]=record_worksheet.chart(data)
    return result
