"""Local Research Designer proposal. The check is independent of this output."""
from pydoc_data import topics

def challenge(issues,prior):
    excerpt=topics.topics["strings"].split("Unrecognized escape sequences")[-1]
    supported=all("invalid escape" in row[2] for row in issues)
    return dict(hypothesis="Literal rewriting removes every SyntaxWarning with an identical syntax tree and compiled operations.",
        alternative="Escape only unknown sequences if raw strings change recognized escapes.",
        counterexample="Recognized newlines and escaped quotes could change the value. Test nested constants and optimized builds.",
        source="Python language reference / strings",excerpt=excerpt[:470],history=prior,
        supported=supported,actions=["raw","selective"] if supported else [],
        veto="Different AST, any new warning or changed bytecode at optimization 0, 1 or 2.",
        question="Can this be corrected without a semantic decision?" if not supported else "Do mixed literals disprove raw conversion?")
