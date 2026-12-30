"""Portable integer cost tool. Generated source is never installed or imported into Valence."""
from pathlib import Path
import json,io,zipfile,subprocess,sys,tempfile
from compiler_repair import git
from repository import sha

NAMES=["grams","cents_per_kg","minutes","cents_per_hour","markup_percent"]
CAPS=[10000,100000,10000,100000,1000]
def emit(language):
    args=", ".join(NAMES)
    raw="(grams * cents_per_kg * 3 + minutes * cents_per_hour * 50) * (100 + markup_percent)"
    if language=="python":
        return (f"def quote_cents({args}):\n"
            f"    for value, bound in zip([{args}], {CAPS}):\n"
            "        if type(value) != int or value < 0 or value > bound:\n"
            "            return -1\n"
            f"    numerator = {raw}\n"
            "    return (numerator + 150000) // 300000")
    if language!="javascript":raise ValueError("Unknown emitter")
    return (f"function quote_cents({args}) {{\n"
        f"  const inputs = [{args}], caps = {CAPS};\n"
        "  for (let i = 0; i < inputs.length; i++) {\n"
        "    if (!Number.isInteger(inputs[i]) || inputs[i] < 0 || inputs[i] > caps[i]) return -1;\n"
        "  }\n"
        f"  const numerator = {raw};\n"
        "  return Math.floor((numerator + 150000) / 300000);\n}")

def page(js):
    fields=["Material • g","Filament • cents/kg","Machine time • min","Machine rate • cents/hour","Markup • %"]
    inputs="".join(f'<label>{label}<input required type="number" min="0" max="{cap}" step="1" value="{v}"></label>'
                   for label,cap,v in zip(fields,CAPS,[120,2400,210,200,30]))
    return """<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Print cost estimator</title>
<style>*{box-sizing:border-box}body{font:16px/1.6 system-ui;background:#101923;color:#ecf3ff;margin:6vh auto;padding:22px;max-width:610px}
h1{letter-spacing:-.04em}label{display:flex;justify-content:space-between;padding:10px 0;gap:12px;align-items:center;border-bottom:1px solid #26354a}
input{border:1px solid #486079;color:white;font:inherit;width:32%;text-align:right;background:#192635;padding:8px;border-radius:8px}
output{font-size:42px;color:#8aefd7;display:block;letter-spacing:-.03em}small,p{color:#b6c8d9}</style>
<small>VALENCE &nbsp; / &nbsp; WORKSHOP</small><h1>Print cost estimator</h1>
<p>Actual machine rates missing. Replace illustrative rates before use. Enter whole numbers.</p>
<section>"""+inputs+"""</section><p>Estimated price in USD, including markup</p>
<output aria-live="polite"></output><small>Rounded to the nearest cent, half up. Excludes labor, rejected prints, shipping and taxes. Markup applies to material and machine time.</small>
<h2>Production allowance</h2>
<p>Allow for repeat attempts before quoting. This scenario assumes identical independent attempts at full material and machine cost. Labor is charged once per successful print.</p>
<label>Reject rate • %<select id="reject"><option>0</option><option>5</option><option>10</option><option>15</option><option>20</option><option>25</option><option>30</option><option>40</option><option>50</option></select></label>
<label>Labor per finished part • USD<select id="labor"></select></label>
<p id="allowance" aria-live="polite"></p>
<script>"""+js+"""
for(let n=0;n<=50;n++)document.querySelector('#labor').add(new Option('$'+n,n))
function update(){
 const args=Array.from(document.querySelectorAll('input'),e=>e.valueAsNumber);
 const price=quote_cents(...args);
 const [g,k,m,h,u]=args, success=100-Number(document.querySelector('#reject').value), labor=Number(document.querySelector('#labor').value);
 const cents=Math.floor((((g*k*3+m*h*50)*100+labor*300000*success)*(100+u)+150000*success)/(300000*success));
 document.querySelector('#allowance').textContent=price<0?'Check inputs':'Including allowance and markup • $'+(cents/100).toFixed(2);
 document.querySelector('output').textContent=price<0?'Check inputs':'$'+(price/100).toFixed(2)
}
document.addEventListener('input',update);update()
</script></html>"""

def documents():
    return {"quote.py":emit("python")+"\n","quote.js":emit("javascript")+"\n",
        "Estimator.html":page(emit("javascript")),
        "README.md":"# Print cost estimator\n\nOpen Estimator.html offline. Both functions take "+", ".join(NAMES)+
        " as whole numbers, each from zero through "+str(CAPS)+" respectively. Return USD cents or -1 for invalid input. For example, quote_cents(120, 2400, 210, 200, 30) returns 1284. The example rates are assumptions. No tax, labor, waste, postage or payment processing. No network or account access.\n"}

def package():
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w") as z:
        for name,text in documents().items():z.writestr(zipfile.ZipInfo(name),text.encode())
    return out.getvalue()

def patch(guard):
    with tempfile.TemporaryDirectory() as temp:
        base=Path(temp)/"empty"
        base.mkdir()
        git(base,"init","-q")
        git(base,"-c","user.name=Valence","-c","user.email=valence@invalid","commit","-qm","Blank tool","--allow-empty")
        tree=Path(temp)/"review"
        guard()
        git(base,"worktree","add","-q","--detach",str(tree),"HEAD")
        for path,source in documents().items():(tree/path).write_bytes(source.encode())
        git(tree,"add","--",".")
        return git(tree,"diff","--cached","--binary","HEAD")

def replay(delta):
    with tempfile.TemporaryDirectory() as temp:
        root=Path(temp)
        (root/"edit.diff").write_bytes(delta)
        git(root,"apply","--whitespace=nowarn","edit.diff")
        return {p.name:p.read_bytes() for p in root.iterdir() if p.name!="edit.diff"}=={k:v.encode() for k,v in documents().items()}
