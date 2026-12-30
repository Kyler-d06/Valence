"""Closed, whole-request quantitative intake for supplied literals only.

No model, code evaluation, file lookup, context inference or job/approval authority.
Existing numeric-list analysis continues through its reviewed native workflow.
"""
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import re

NUM=r"[-+]?\d{1,9}(?:\.\d{1,6})?"
# Each alias maps to a canonical unit, dimension and exact scale to its base.
UNITS={}
def _unit(symbol, dimension, scale, *aliases):
    for alias in (symbol,*aliases):
        UNITS[alias.casefold()]=(symbol,dimension,Fraction(scale))
_unit("s","time",1,"sec","secs","second","seconds")
_unit("ms","time",Fraction(1,1000),"millisecond","milliseconds")
_unit("min","time",60,"minute","minutes","mins")
_unit("h","time",3600,"hour","hours","hr","hrs")
_unit("day","time",86400,"days")
_unit("g","mass",1,"gram","grams")
_unit("mg","mass",Fraction(1,1000),"milligram","milligrams")
_unit("kg","mass",1000,"kilogram","kilograms")
_unit("m","length",1,"meter","meters","metre","metres")
_unit("mm","length",Fraction(1,1000),"millimeter","millimeters","millimetre","millimetres")
_unit("cm","length",Fraction(1,100),"centimeter","centimeters","centimetre","centimetres")
_unit("km","length",1000,"kilometer","kilometers","kilometre","kilometres")
_unit("byte","data",1,"bytes")
for symbol,scale in (("KB",1000),("MB",1000000),("GB",1000000000),
                     ("KiB",1024),("MiB",1048576),("GiB",1073741824)):
    full={"KB":"kilobyte","MB":"megabyte","GB":"gigabyte","KiB":"kibibyte","MiB":"mebibyte","GiB":"gibibyte"}[symbol]
    _unit(symbol,"data",scale,full,full+"s")
# Count nouns are distinct, never silently interchanged.
for item in ("unit","item","piece","part","job","task","test","request","token","file","page","sample"):
    _unit(item,"count:"+item,1,item+"s")
_unit("USD","currency:USD",1,"usd","dollar","dollars","$")
UNIT="(?:"+"|".join(re.escape(x) for x in sorted(UNITS,key=len,reverse=True))+")"
TIME="(?:"+"|".join(re.escape(x) for x in sorted((x for x,v in UNITS.items() if v[1]=="time"),key=len,reverse=True))+")"
QUANTITY=rf"(?:\$\s*{NUM}|{NUM}(?:\s*{UNIT})?)"
PERCENT=rf"{NUM}\s*(?:%|percent|per cent)"
RATE=rf"{QUANTITY}\s*(?:per\s+|/)\s*{TIME}"
PREFIX=r"(?:(?:please\s+)?(?:calculate|compute|find|determine|work out|show|tell me)\s+|(?:what (?:is|are)|how much is|what's)\s+)?"
CLARIFY="Provide both exact values and compatible units; do not assume a missing value."

@dataclass(frozen=True)
class Quantity:
    value:Fraction
    unit:str=""
    dimension:str=""
    scale:Fraction=Fraction(1)
    def in_unit(self,other):
        if self.dimension!=other.dimension:
            raise ValueError("Use compatible units for both values, or make both unitless.")
        return self.value*self.scale/other.scale

def quantity(raw):
    raw=raw.strip()
    if raw.startswith("$"):
        value,unit=raw[1:].strip(),"$"
    else:
        m=re.fullmatch(rf"({NUM})(?:\s*({UNIT}))?",raw)
        if not m:raise ValueError("Give an explicit number and supported unit.")
        value,unit=m.groups()
    if not unit:return Quantity(Fraction(value))
    symbol,dim,scale=UNITS[unit]
    return Quantity(Fraction(value),symbol,dim,scale)

def percent(raw):
    return Fraction(re.fullmatch(rf"({NUM})\s*(?:%|percent|per cent)",raw)[1])

def rate(raw):
    m=re.fullmatch(rf"({QUANTITY})\s*(?:per\s+|/)\s*({TIME})",raw)
    return quantity(m[1]),quantity("1 "+m[2])

def show(value):
    """Exact decimal when short; otherwise exact fraction and 6-decimal approximation."""
    value=Fraction(value)
    if value.denominator==1:return str(value.numerator)
    # Exact integer rounding; never use floats for arithmetic or display.
    scale=10**6
    n=abs(value.numerator)*scale
    q,r=divmod(n,value.denominator)
    if 2*r>=value.denominator:q+=1
    whole,places=divmod(q,scale)
    dec=f"{'-' if value<0 and q else ''}{whole}.{places:06d}".rstrip("0").rstrip(".")
    if Fraction(dec)==value:return dec
    return f"{value.numerator}/{value.denominator} (approximately {dec})"

def label(value,unit=""):
    display=unit+"s" if value!=1 and unit in ("unit","item","piece","part","job","task","test","request","token","file","page","sample","day","byte") else unit
    suffix=" "+display if display and display!="%" else display
    return show(value)+suffix

def record(op, operands, value, unit, formula, note=""):
    result={"numerator":value.numerator,"denominator":value.denominator,"unit":unit}
    return {"operation":op,"operands":operands,"result":result,
            "formula":formula,"answer":f"{label(value,unit)}.\nCalculation: {formula}."+(" "+note if note else "")}

def packed(q):
    return {"numerator":q.value.numerator,"denominator":q.value.denominator,"unit":q.unit}
def raw_fraction(v):
    return {"numerator":v.numerator,"denominator":v.denominator}

def _percentage(p,q):
    p,q=percent(p),quantity(q)
    return record("percent_of",[raw_fraction(p),packed(q)],p*q.value/100,q.unit,
                  f"{show(p)} ÷ 100 × {label(q.value,q.unit)}")

def _ratio(a,b,subset=False):
    a,b=quantity(a),quantity(b);av=a.in_unit(b)
    if b.value<=0 or av<0:raise ValueError("The total must be greater than zero and the amount nonnegative.")
    if subset and av>b.value:raise ValueError("An out-of count cannot exceed its total. Confirm the two values.")
    return record("part_percent",[packed(a),packed(b)],av*100/b.value,"%",
                  f"{label(av,b.unit)} ÷ {label(b.value,b.unit)} × 100")

def _change(a,b):
    a,b=quantity(a),quantity(b);bv=b.in_unit(a)
    if a.value<=0:raise ValueError("Percentage change requires a positive starting value. For a zero start, ask for the absolute change.")
    result=(bv-a.value)*100/a.value
    direction="increase" if result>0 else "decrease" if result<0 else "no change"
    return record("percentage_change",[packed(a),packed(b)],result,"%",
                  f"({label(bv,a.unit)} − {label(a.value,a.unit)}) ÷ {label(a.value,a.unit)} × 100",
                  f"Direction: {direction}; the sign indicates the direction.")

def _adjust(q,p,direction):
    q,p=quantity(q),percent(p)
    if p<0:raise ValueError("Give a nonnegative percentage and choose increase or decrease.")
    v=q.value*(1+direction*p/100)
    return record("increase_by" if direction==1 else "decrease_by",[packed(q),raw_fraction(p)],v,q.unit,
                  f"{label(q.value,q.unit)} × (1 {'+' if direction==1 else '−'} {show(p)} ÷ 100)")

def _convert(value,target):
    q=quantity(value);t=quantity("1 "+target)
    if not q.unit:raise ValueError("What is the starting unit?")
    if q.dimension!=t.dimension:raise ValueError("The starting and target units measure different quantities. Choose compatible units.")
    return record("unit_conversion",[packed(q),{"unit":t.unit}],q.in_unit(t),t.unit,
                  f"{label(q.value,q.unit)} × {show(q.scale/t.scale)} {t.unit} per {q.unit}")

def _quantity_at(rate_text,duration):
    q,t=rate(rate_text);d=quantity(duration)
    if not q.unit or q.value<0 or d.value<0:raise ValueError("Specify a nonnegative rate quantity with units and a nonnegative duration.")
    periods=d.in_unit(t)
    return record("quantity_at_rate",[packed(q),packed(t),packed(d)],q.value*periods,q.unit,
                  f"{label(q.value,q.unit)} per {t.unit} × {label(periods,t.unit)}",
                  "Assumes a constant rate; fractional counts are arithmetic estimates.")

def _duration(target,rate_text):
    target=quantity(target);q,t=rate(rate_text)
    amount=target.in_unit(q)
    if not q.unit or q.value<=0 or amount<0:raise ValueError("Specify a positive rate and nonnegative target, with matching quantity units.")
    return record("time_at_rate",[packed(target),packed(q),packed(t)],amount/q.value,t.unit,
                  f"{label(amount,q.unit)} ÷ ({label(q.value,q.unit)} per {t.unit})",
                  "Assumes a constant rate with no downtime.")

def _rate_for(amount,duration):
    q,d=quantity(amount),quantity(duration)
    if not q.unit or d.dimension!="time" or q.value<0 or d.value<=0:
        raise ValueError("Give a nonnegative amount with units and a duration greater than zero with time units.")
    return record("rate_from_amount_time",[packed(q),packed(d)],q.value/d.value,q.unit+"/"+d.unit,
                  f"{label(q.value,q.unit)} ÷ {label(d.value,d.unit)}")

def _target(current,target):
    a,b=quantity(current),quantity(target);av=a.in_unit(b)
    if av<0 or b.value<0:raise ValueError("Provide nonnegative current and target quantities.")
    gap=max(Fraction(0),b.value-av)
    return record("remaining_to_target",[packed(a),packed(b)],gap,b.unit,
                  f"max(0, {label(b.value,b.unit)} − {label(av,b.unit)})",
                  "The target is already reached." if gap==0 else "")

OPS={"+":"add","plus":"add","-":"subtract","minus":"subtract","*":"multiply","times":"multiply","multiplied by":"multiply",
     "/":"divide","divided by":"divide"}
def _binary(a,op,b):
    a,b=quantity(a),quantity(b);kind=OPS[op]
    if kind in ("add","subtract"):
        bv=b.in_unit(a);v=a.value+bv if kind=="add" else a.value-bv;u=a.unit
        right=label(bv,a.unit);symbol="+" if kind=="add" else "−"
    elif kind=="multiply":
        if a.unit and b.unit:raise ValueError("Multiplication of two unit-bearing quantities needs an explicit output dimension.")
        v=a.value*b.value;u=a.unit or b.unit;right=label(b.value,b.unit);symbol="×"
    else:
        if b.value==0:raise ValueError("Division by zero is undefined. Provide a nonzero divisor.")
        if b.unit:
            if not a.unit:raise ValueError("Specify an explicit output unit for division by a unit-bearing quantity.")
            bv=b.in_unit(a);v=a.value/bv;u="";right=label(bv,a.unit)
        else:v=a.value/b.value;u=a.unit;right=label(b.value)
        symbol="÷"
    return record(kind,[packed(a),packed(b)],v,u,f"{label(a.value,a.unit)} {symbol} {right}")

# Composition is limited to one named arithmetic operation. All expressions
# consume the entire request, using shared typed operands instead of arbitrary text.
RULES=(
 (rf"{PREFIX}({PERCENT})\s+of\s+({QUANTITY})",_percentage),
 (rf"{PREFIX}(?:what )?(?:percent|percentage)\s+(?:is|are)\s+({QUANTITY})\s+of\s+({QUANTITY})",lambda a,b:_ratio(a,b)),
 (rf"{PREFIX}(?:what )?(?:percent|percentage)\s+(?:is|are)\s+({QUANTITY})\s+out of\s+({QUANTITY})",lambda a,b:_ratio(a,b,True)),
 (rf"({QUANTITY})\s+is\s+what\s+(?:percent|percentage)\s+of\s+({QUANTITY})",_ratio),
 (rf"(?:what(?:'s| is)\s+the\s+|calculate\s+(?:the\s+)?|find\s+(?:the\s+)?)(?:percent|percentage)\s+(?:change|increase|decrease)\s+from\s+({QUANTITY})\s+to\s+({QUANTITY})",_change),
 (rf"(?:please\s+)?increase\s+({QUANTITY})\s+by\s+({PERCENT})",lambda q,p:_adjust(q,p,1)),
 (rf"(?:please\s+)?decrease\s+({QUANTITY})\s+by\s+({PERCENT})",lambda q,p:_adjust(q,p,-1)),
 (rf"{PREFIX}({PERCENT})\s+off\s+({QUANTITY})",lambda p,q:_adjust(q,p,-1)),
 (rf"(?:please\s+)?convert\s+({QUANTITY})\s+(?:to|into)\s+({UNIT})",_convert),
 (rf"how many\s+({UNIT})\s+(?:is(?: in)?|are(?: in)?|in)\s+({QUANTITY})",lambda t,q:_convert(q,t)),
 (rf"(?:calculate\s+)?(?:the\s+)?(?:quantity|amount|total)\s+at\s+({RATE})\s+for\s+({QUANTITY})",_quantity_at),
 (rf"at\s+({RATE})\s+for\s+({QUANTITY})[, ]+how (?:many|much)\s+({UNIT})",lambda r,d,u:_answer_unit(_quantity_at(r,d),u)),
 (rf"how long(?:\s+would it take)?\s+to\s+(?:produce|make|process|complete|reach)\s+({QUANTITY})\s+at\s+({RATE})",_duration),
 (rf"(?:what(?:'s| is)\s+the|calculate\s+(?:the\s+)?|find\s+(?:the\s+)?)\s*rate\s+(?:for|of)\s+({QUANTITY})\s+(?:over|in)\s+({QUANTITY})",_rate_for),
 (rf"how many more\s+({UNIT})\s+to\s+reach\s+({QUANTITY})\s+from\s+({QUANTITY})",lambda u,t,a:_target_with_unit(a,t,u)),
 (rf"(?:what is|calculate|find)\s+(?:the\s+)?(?:remaining|gap)\s+(?:to reach|to)\s+({QUANTITY})\s+from\s+({QUANTITY})",lambda t,a:_target(a,t)),
 (rf"{PREFIX}({QUANTITY})\s*(plus|minus|times|multiplied by|divided by|[+*/-])\s*({QUANTITY})",_binary),
)
def _answer_unit(result,alias):
    if result["result"]["unit"]!=UNITS[alias][0]:
        raise ValueError("Ask for the same quantity unit as the stated rate, or request a separate unit conversion.")
    return result

def _target_with_unit(a,b,u):
    # The noun in "how many more units" establishes explicit count units for
    # bare quantities; no unspecified quantity dimension is guessed.
    qa,qb=quantity(a),quantity(b)
    if not qa.unit:a=a+" "+u
    if not qb.unit:b=b+" "+u
    return _answer_unit(_target(a,b),u)

MISSING=(
 (rf"(?:what )?(?:percent|percentage)\s+(?:is|are)\s+{QUANTITY}", "What total should I use as the denominator?"),
 (rf"{PREFIX}{PERCENT}\s+of", "What starting quantity is the percentage of?"),
 (rf"(?:what(?:'s| is)\s+the\s+|calculate\s+(?:the\s+)?)(?:percent|percentage)\s+(?:change|increase|decrease)\s+from\s+{QUANTITY}", "What is the ending value?"),
 (rf"(?:please\s+)?convert\s+{NUM}\s+(?:to|into)\s+{UNIT}", "What is the starting unit?"),
 (rf"how long(?:\s+would it take)?\s+at\s+{RATE}", "What quantity must be completed at that rate?"),
 (rf"(?:calculate\s+)?(?:the\s+)?(?:quantity|amount|total)\s+at\s+{RATE}", "For what duration, including its time unit?"),
 (rf"(?:what(?:'s| is)\s+the\s+|calculate\s+(?:the\s+)?)change\s+from\s+{QUANTITY}\s+to\s+{QUANTITY}", "Do you want the absolute change or the percentage change?"),
)

def parse(raw):
    if type(raw) is not str or not 1<=len(raw)<=400 or not raw.isascii():return None
    text=" ".join(raw.strip().casefold().rstrip("?!").strip().split())
    if text.endswith("."):text=text[:-1]
    if not text:return None
    # A bare slash/hyphen date-shaped string is not a complete arithmetic intent.
    if re.fullmatch(r"\d{1,2}[-/]\d{1,2}",text):return None
    ambiguous_data=any(m.group() not in ("KB","MB","GB","KiB","MiB","GiB") for m in re.finditer(r"(?i)(?<![a-z])(?:[kmg]i?b)(?![a-z])",raw))
    for pattern,fn in RULES:
        match=re.fullmatch(pattern,text)
        if not match:continue
        try:
            if ambiguous_data:raise ValueError("Do you mean bytes (MB, MiB) or bits? Please use unambiguous byte units.")
            result=fn(*match.groups());result["status"]="calculated"
        except ValueError as exc:
            result={"status":"clarify","answer":str(exc)}
        except (ZeroDivisionError,KeyError):
            result={"status":"clarify","answer":CLARIFY}
        break
    else:
        for pattern,question in MISSING:
            if re.fullmatch(pattern,text):
                result={"status":"clarify","answer":question};break
        else:return None
    result["input_sha256"]=hashlib.sha256(raw.encode("utf8")).hexdigest()
    result["schema"]="valence-supplied-quantity/1"
    return result
