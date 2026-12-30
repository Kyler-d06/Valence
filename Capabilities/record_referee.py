"""Detached result oracle. No dependency on the Coding worker."""
import ast
import feature_record_referee
import csv
import io
import json
from collections import Counter
from html.parser import HTMLParser
import record_worksheet

class Cells(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values=[]
        self.cell=False

    def handle_starttag(self,tag,attrs):
        if tag=="td":self.cell=True

    def handle_endtag(self,tag):
        if tag=="td":self.cell=False

    def handle_data(self,data):
        if self.cell:self.values.append(data)

def check_html(text,template,rows):
    parser=Cells()
    parser.feed(text)
    return text==template and parser.values==[str(v) for row in rows for v in row]

def supply(initial,use,pack,days,choice):
    residual=initial-days*use
    lost=max(0,-residual)
    need=7*use-max(0,residual)
    quantity=0
    if choice!="none" and need>0:
        quantity=need if choice=="exact" else ((need+pack-1)//pack)*pack
    return [quantity,lost+max(0,need-quantity),max(0,quantity-need)]

def reference(spec,src):
    family=spec["family"]
    args=spec["parameters"]
    if family in feature_record_referee.OPS:
        return feature_record_referee.reference(spec,src)
    if family=="stock":
        a,b=spec["inputs"]
        demand={r["item"]:int(r["daily"]) for r in csv.DictReader(io.StringIO(src[b]))}
        result={}
        for day in (args[0],args[0]+1,args[0]+2):
            options={k:[] for k in ("none","exact","packs")}
            for row in csv.DictReader(io.StringIO(src[a])):
                item=row["item"]
                for choice,rows in options.items():
                    rows.append([item,*supply(int(row["on_hand"]),demand[item],int(row["pack"]),day,choice)])
            result[str(day)]=options
        return dict(lead=args[0],days=result)
    if family=="convert":
        a,b=spec["inputs"]
        rows=json.loads(src[a])+json.loads(src[b])
        keys=list(rows[0])
        return dict(columns=keys,rows=[list(map(row.__getitem__,keys)) for row in rows])
    if family=="group":
        value,key=args
        counts=Counter()
        for path in spec["inputs"]:
            for row in csv.DictReader(io.StringIO(src[path])):
                counts[row[key]]+=int(row[value])
        return dict(columns=[key,value],rows=[[k,counts[k]] for k in sorted(counts)
                                             if not spec["omit_zero"] or counts[k]!=0])
    expected={}
    for name,text in src.items():
        if name.endswith(".py"):
            key,old,new=args
            tree=ast.parse(text)
            call=tree.body[-1].value
            node=next(x.value for x in call.keywords if x.arg=="default")
            if (family!="cli" or ast.literal_eval(call.args[0])!="--"+key or
                ast.literal_eval(node)!=old or node.lineno!=3):
                raise ValueError("Unexpected CLI source")
            lines=text.splitlines(True)
            lines[2]=lines[2][:node.col_offset]+str(new)+lines[2][node.end_col_offset:]
            expected[name]="".join(lines)
        else:
            obj=json.loads(text)
            if family=="alias":
                key,new=args
                obj=[{**r,new:r[key]} for r in obj]
            elif family in ("config","cli"):
                key,old,new=args
                if obj[key]!=old:
                    raise ValueError("Incorrect original default")
                obj={**obj,key:new}
            else:
                raise ValueError("Unsupported reference")
            expected[name]=json.dumps(obj,indent=2)+"\n"
    return dict(files=expected)

def verify(spec,src,files):
    ref=reference(spec,src)
    if set(files)!=set(spec["outputs"]):
        return False
    if "files" in ref:
        return files==ref["files"]
    if spec["family"]=="stock":
        cells=[row for options in ref["days"].values() for rows in options.values() for row in rows]
        return check_html(files[spec["outputs"][0]],record_worksheet.inventory(ref),cells)
    rows=[ref["columns"],*ref["rows"]]
    text="".join(",".join(map(str,row))+"\n" for row in rows)
    if files[spec["outputs"][0]]!=text:
        return False
    return len(files)==1 or check_html(files[spec["outputs"][1]],record_worksheet.chart(ref),ref["rows"])
