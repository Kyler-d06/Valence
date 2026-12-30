"""Whole-request conversational bindings for already registered local recipes.

No lookup, authority, IO or execution. Argument bytes (including filename case)
come from the input; this layer never guesses a path or a workspace.
"""
from dataclasses import dataclass
import json
import re

# Follow the existing deliverables numeric domain, without accepting empty
# fields, ignoring a qualifier, or changing precision.
NUMBER = r"-?[0-9]{1,9}(?:\.[0-9]{1,6})?"
SERIES = rf"{NUMBER}(?:(?: *, *| +){NUMBER}){{0,127}}"
NAME = r"[A-Za-z][A-Za-z0-9_-]{0,39}"
TOPIC = r"[A-Za-z0-9_]{2,48}"

@dataclass(frozen=True)
class Binding:
    recipe: str
    argument: str
    native: str

def unwrap(text):
    text = re.sub(r"^(?:(?:could|can|would) you (?:please )?|please |for review, )",
                  "", text.strip(), count=1, flags=re.I)
    # A single terminal punctuation mark is a sentence wrapper, never part
    # of an accepted decimal or filename.
    return text.removesuffix("?").removesuffix(".").rstrip(" ")

def atom(text, native=False):
    numeric = (r"(?:give|show|report|calculate|compute|prepare) (?:me )?"
               r"(?:the |a )?(?:descriptive statistics|summary statistics|statistical summary|"
               r"count, (?:sum|total), mean and median|count, range, total, mean and median)"
               r" (?:for|of|on)\s*[:]? +")
    if native:
        numeric = rf"(?:{numeric}|analy[sz]e +)"
    if match := re.fullmatch(rf"{numeric}({SERIES})", text, re.I | re.ASCII):
        return Binding("data", match[1], "Analyze " + match[1])
    if match := re.fullmatch(
        rf"(?:(?:show|find|identify|list) (?:the )?(?:tests (?:affected by|related to|for)|"
        rf"test impact (?:of|for))|(?:inspect|review|check) (?:the )?(?:repo|repository|"
        rf"codebase) for (?:test )?impact (?:of|for)) ({TOPIC})", text, re.I | re.ASCII):
        return Binding("impact", match[1], "Inspect project for " + match[1])
    if re.fullmatch(r"(?:compare|check|reconcile) (?:the )?(?:existing |saved )?"
                    r"(?:repair receipts|repair review results|recorded repair evidence)", text, re.I):
        return Binding("audit", "", "Compare repair evidence")
    if re.fullmatch(r"(?:check|review) (?:the )?(?:existing |recorded )?"
                    r"(?:logic and calculations|arithmetic and reasoning)", text, re.I):
        return Binding("reasoning", "", "Reasoning review")
    if match := re.fullmatch(
        rf"(?:for a review copy, )?(?:make|prepare|create) (?:a )?csv from "
        rf"({NAME}\.json) and ({NAME}\.json) (?:called|named) ({NAME}\.csv)"
        rf" (?:in input order|preserving order)", text, re.I | re.ASCII):
        return Binding("records", "", "Convert {} and {} to {} preserving order".format(*match.groups()))
    if native:
        if text.casefold() == "compare repair evidence":
            return Binding("audit", "", "Compare repair evidence")
        if text.casefold() == "reasoning review":
            return Binding("reasoning", "", "Reasoning review")

LINK = re.compile(r" +((?:and )?then|in parallel with) +", re.I)

def normalize(query):
    if not 1 <= len(query) <= 1000 or any(ord(c) < 32 for c in query):
        return None
    q = unwrap(query)
    if item := atom(q):
        return item.native
    parts = LINK.split(q)
    # Require a newly recognized whole clause; established native sequences
    # retain their old parser, grants and behavior.
    if len(parts) not in (3, 5) or not any(atom(p) for p in parts[::2]):
        return None
    bindings = [atom(p, native=True) for p in parts[::2]]
    if not all(bindings) or any(x.recipe == "records" for x in bindings):
        return None
    if len({x.recipe for x in bindings}) != len(bindings):
        return None
    # Mixing dependencies with parallel groups is underspecified in a flat
    # phrase; don't reinterpret the requested graph.
    links = [p.casefold() for p in parts[1::2]]
    if "in parallel with" in links and any(x != "in parallel with" for x in links):
        return None
    nodes = [dict(recipe=x.recipe, input=x.argument,
                  after=i-1 if i and links[i-1] != "in parallel with" else -1,
                  gate="always", review=False) for i,x in enumerate(bindings)]
    return "Workflow " + json.dumps(nodes, ensure_ascii=True, separators=(",", ":"))

def unbound_sequence(query):
    """A recognized new clause plus an unsupported join must not degrade."""
    if len(query)>1000:
        return False
    text = unwrap(query)
    joins = r"[;\n]| +(?:then if successful|and then|in parallel with|and also|followed by|then|and|also|plus|or|but) +"
    for link in re.finditer(joins, text, re.I):
        if atom(text[:link.start()].strip()) or atom(text[link.end():].strip()):
            return True
    return False
