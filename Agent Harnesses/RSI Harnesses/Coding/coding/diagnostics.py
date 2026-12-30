"""Optional diagnostics from a PUBLIC failed test only. Never use hidden cases."""
def diagnose(case):
    got=case.get("got")
    expected=case.get("want")
    if type(got) in (int,float) and abs(got)>2**53-1:
        return ("The computed result exceeds JavaScript's safe integer range even though the "
                "inputs may be valid. Check Number.isSafeInteger on the computed result itself before returning it.")
    if type(got)!=type(expected):
        return "Check the exact return type and distinguish null, zero, false and strings."
    if type(got) in (int,float) and got and got==-expected:
        return "Check operand order and preserve the sign of the result."
    return "Recheck boundary comparisons and rule precedence."
