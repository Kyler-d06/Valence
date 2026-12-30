"""Bounded source-to-source record extensions. No executing or importing target modules."""
import ast,json,re
OPS={"legacy_reader","safe_int","bool_flag"}

def require(ok):
    if not ok:raise ValueError("Unsupported source shape for scoped feature; no work authorized")

def single_return(text):
    # Exact two-line, ASCII, ordinary one-argument function; no decorators, defaults or other effects.
    m=re.fullmatch(r'def ([A-Za-z][A-Za-z0-9_]*)\(([A-Za-z][A-Za-z0-9_]*)\):\n    return ([^\r\n]+)\n',text)
    require(m is not None)
    f=ast.parse(text).body[0]
    require(isinstance(f,ast.FunctionDef) and isinstance(f.body[0],ast.Return) and len(f.body)==1)
    return m,f

def transform(spec,src):
    family=spec["family"]
    a=spec["inputs"][0];text=src[a]
    args=spec["parameters"]
    if family=="legacy_reader":
        new,old=args
        m,f=single_return(text)
        arg=m[2]
        exp=ast.parse(f'{arg}[{old!r}]',mode="eval").body
        require(new!=old and ast.dump(f.body[0].value)==ast.dump(exp))
        witness=spec["inputs"][1]
        require(witness!=a and len(ast.parse(src[witness]).body)>0)
        expr=f'{arg}[{json.dumps(new)}] if {json.dumps(new)} in {arg} else {arg}[{json.dumps(old)}]'
        return {"files":{a:text[:m.start(3)]+expr+text[m.end(3):]}}
    if family=="safe_int":
        m,f=single_return(text)
        arg=m[2]
        require(m[1] not in ("int","ValueError") and arg not in ("int","ValueError")
            and ast.dump(f.body[0].value)==ast.dump(ast.parse(f"int({arg})",mode="eval").body))
        candidate=text[:m.start(3)-len('return ')]+f"try:\n        return int({arg})\n    except ValueError:\n        return None\n"
        ast.parse(candidate)
        return {"files":{a:candidate}}
    if family=="bool_flag":
        key=args[0]; b=spec["inputs"][1]
        setup=re.fullmatch(r'import argparse\n([A-Za-z][A-Za-z0-9_]*) = argparse\.ArgumentParser\(\)\n',text)
        require(setup is not None and setup[1]!="argparse")
        # Parse via established strict flat JSON validator (existing integer/label inputs).
        from record_changes import read_json
        obj=read_json(src[b]);require(key not in obj)
        return {"files":{a:text+f'{setup[1]}.add_argument("--{key}", action="store_true")\n',
                         b:json.dumps(obj|{key:False},indent=2)+"\n"}}
    raise ValueError("Unknown feature")
