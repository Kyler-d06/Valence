"""Independent AST/data reference. No imports or execution of source modules."""
import ast,json,re
OPS={"legacy_reader","safe_int","bool_flag"}

def need(condition):
    if not condition:raise ValueError("Feature baseline or reference mismatch")

def unary(text):
    # Deliberately independent AST structure check, with a narrow byte-preservation oracle.
    tree=ast.parse(text)
    need(len(tree.body)==1 and isinstance(tree.body[0],ast.FunctionDef))
    f=tree.body[0];a=f.args
    need(len(a.args)==1 and not (a.posonlyargs or a.kwonlyargs or a.defaults or a.vararg or a.kwarg
         or f.returns or f.decorator_list or f.type_params or a.args[0].annotation))
    need(len(f.body)==1 and isinstance(f.body[0],ast.Return))
    arg=a.args[0].arg
    need(text.splitlines()==[f"def {f.name}({arg}):",f"    return {ast.get_source_segment(text,f.body[0].value)}"] and text.endswith("\n"))
    return f,arg

def reference(spec,src):
    family=spec["family"];a=spec["inputs"][0];text=src[a]
    if family=="legacy_reader":
        new,old=spec["parameters"];f,arg=unary(text);expr=f.body[0].value
        need(new!=old and isinstance(expr,ast.Subscript) and isinstance(expr.value,ast.Name)
             and expr.value.id==arg and isinstance(expr.slice,ast.Constant) and expr.slice.value==old)
        need(len(ast.parse(src[spec["inputs"][1]]).body)>0)
        out=f"def {f.name}({arg}):\n    return {arg}[{json.dumps(new)}] if {json.dumps(new)} in {arg} else {arg}[{json.dumps(old)}]\n"
        return {"files":{a:out}}
    if family=="safe_int":
        f,arg=unary(text); expr=f.body[0].value
        need(f.name not in ("int","ValueError") and arg not in ("int","ValueError"))
        need(isinstance(expr,ast.Call) and isinstance(expr.func,ast.Name) and expr.func.id=="int"
             and len(expr.args)==1 and isinstance(expr.args[0],ast.Name) and expr.args[0].id==arg and not expr.keywords)
        out=f"def {f.name}({arg}):\n    try:\n        return int({arg})\n    except ValueError:\n        return None\n"
        return {"files":{a:out}}
    if family=="bool_flag":
        key=spec["parameters"][0];b=spec["inputs"][1]
        mod=ast.parse(text)
        need(len(mod.body)==2 and isinstance(mod.body[0],ast.Import) and isinstance(mod.body[1],ast.Assign))
        imp,assign=mod.body
        need(len(imp.names)==1 and imp.names[0].name=="argparse" and imp.names[0].asname is None
             and len(assign.targets)==1 and isinstance(assign.targets[0],ast.Name))
        var=assign.targets[0].id
        need(var!="argparse" and ast.dump(assign.value)==ast.dump(ast.parse("argparse.ArgumentParser()",mode="eval").body))
        need(text==f"import argparse\n{var} = argparse.ArgumentParser()\n")
        def distinct(pairs):
            need(len(dict(pairs))==len(pairs));return dict(pairs)
        obj=json.loads(src[b],object_pairs_hook=distinct)
        need(type(obj)==dict and 0<len(obj)<=32 and key not in obj)
        # Validate the public record schema, independently of producer.
        need(all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,39}",k) and
            (type(v)==int and 0<=v<10**8 or type(v)==str and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,47}",v))
            for k,v in obj.items()))
        return {"files":{a:text+f'{var}.add_argument("--{key}", action="store_true")\n',
                         b:json.dumps({**obj,key:False},indent=2)+"\n"}}
    raise ValueError("Unknown feature")
