"""Experimenter oracle. Compile only. Never load a target as executable code."""
import ast
import warnings
import types
import hashlib

def diagnostics(data):
    with warnings.catch_warnings(record=True) as seen:
        warnings.simplefilter("always")
        compile(data,"subject.py","exec",dont_inherit=True)
        return [(w.lineno,w.category.__name__,str(w.message)) for w in seen]

def semantics(code):
    # Ignore columns and line table byte offsets. Compare nested code too.
    return (code.co_code, code.co_flags, code.co_names, code.co_varnames,
            code.co_freevars, code.co_cellvars, code.co_exceptiontable,
            tuple(semantics(v) if isinstance(v,types.CodeType)
                  else (type(v),repr(v)) for v in code.co_consts))

def judge(before, after):
    old=diagnostics(before)
    if not any(w[1]=="SyntaxWarning" for w in old) or diagnostics(after):
        return False
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        new=ast.parse(after, type_comments=True)
        warnings.simplefilter("ignore")
        if ast.dump(new)!=ast.dump(ast.parse(before,type_comments=True)):
            return False
        for level in range(3):
            if semantics(compile(before,"subject.py","exec",dont_inherit=True,optimize=level)) != semantics(
                compile(after,"subject.py","exec",dont_inherit=True,optimize=level)):
                return False
    return True

def inspect_pair(before,after):
    return dict(accepted=judge(before,after),baseline=len(diagnostics(before)),
                remaining=len(diagnostics(after)),sha=hashlib.sha256(after).hexdigest())
