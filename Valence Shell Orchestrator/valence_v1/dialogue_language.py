"""Interpret read-only dialogue. Never generate a command, path, grant or job ID."""
import re
from difflib import SequenceMatcher
from dataclasses import dataclass
from discourse_reference import resolve as scoped_reference, source_medium


@dataclass(frozen=True)
class Reference:
    topic: str = ""
    name: str = ""
    option: int | None = None
    medium: str = ""
    explicit: bool = False


def head(word):
    # Only repair the initial dialogue verb. Never guess at project names, actions or arguments.
    pool = ("describe","summarize","summarise","explain","continue","resume","locate","where","find")
    if not 4 <= len(word) <= 10 or word in pool:
        return word
    def near(target):
        small,large = sorted((word,target),key=len)
        if len(small)==len(large):
            diff=[i for i,(a,b) in enumerate(zip(word,target)) if a!=b]
            return (len(target)>=6 and len(diff)==1) or (len(diff)==2 and diff[1]==diff[0]+1
                    and word[diff[0]:diff[1]+1][::-1]==target[diff[0]:diff[1]+1])
        return len(target)>=6 and len(large)==len(small)+1 and any(large[:i]+large[i+1:]==small for i in range(len(large)))
    matches=[w for w in pool if w[0]==word[0] and near(w)]
    return matches[0] if len(matches)==1 else word


def normalize(raw):
    text = " ".join(raw.translate(str.maketrans("’“”", "'\"\"")).split()).strip(" .!?")
    text = re.sub(r"(?i)^(what|where|how|who|there)'s\b", r"\1 is", text)
    text = re.sub(r"(?i)^(?:(?:please|hey valence|actually|sorry|instead|well|ok(?:ay)?|"
                  r"(?:could|can|would|will) you|let's|let us)[, ]+){1,4}", "", text)
    text = re.sub(r"(?i)[, ]+(?:please|thanks|for me)$", "", text)
    first, gap, rest = text.partition(" ")
    return head(first.casefold()) + gap + rest


def launch_status(text):
    return re.fullmatch(r"(?:did|has|was|is|have) (?:that|this|it|the (?:plan|preview|job)) (?:start(?:ed)?(?: anything| a job| work)?|launch(?:ed)?(?: anything| a job)?|run(?:ning)?(?: anything)?|actually (?:start|run)(?: anything)?)",text)

def prohibited(text):
    # Questions about whether an earlier job started are observations, not execution.
    if launch_status(text):
        return False
    # Requests to dispose of the preview also invalidate the referent.
    return re.search(r"\b(?:forget|scratch|nevermind|never mind|drop|dismiss|abandon|unapproved|"
                     r"recordings?|installer|exfiltrate|forward|transmit|ship|sync|export to)\b", text) or (
        re.search(r"\b(?:run|launch|execute|open|unpack|extract|start|invoke)\b", text)
        and re.search(r"\b(?:it|that|this|them|archive|zip|download\w*|software|code|scripts?|exe)\b", text))


def system_topic(text):
    if text.startswith(("search what ","search how ","search which ","search who ")):
        return system_topic(text[7:])
    words = set(re.findall(r"[\w-]+", text))
    ask = text.startswith(("what", "which ", "how ", "who ", "are ", "is ", "can ", "could ",
                           "will ", "would ", "should ", "do ", "does ", "when ", "why ", "where ",
                           "tell ", "explain ", "show ", "list ", "describe ", "compare ", "give "))
    # A consultation question concerns escalation, not the local model inventory.
    if ask and re.search(r"\b(?:second opinion|outside model|external (?:model|assistant)|another (?:ai|assistant)|independent advice)\b",text):
        return "limits"
    if ask and re.search(r"\b(?:what (?:can|could) (?:i|we) (?:accomplish|achieve|do) with (?:you|valence|this system)|what (?:is|are) (?:you|valence|this system) (?:for|good at)|what (?:kind|sort|type)s? of (?:work|tasks|things) (?:can|could) (?:you|valence) (?:do|handle|help with)|how (?:would|could|can) (?:you|valence) (?:assist|help)(?: me| us)?)\b",text):
        return "capabilities"
    if ask or text.startswith(("learn ","teach ")) or len(words) == 1:
        if words & {"external", "provider", "providers"}:
            return "limits"
        if words & {"bonsai","neutrino","neutrino-2","femto","jevos"}:
            return "models"
        # Generic model education is not a request for live inventory.
        if words & {"models","model","vram","ram"} and (
                words & {"available","installed","inventory","free","current","running","selected","loaded","remaining"}
                or re.search(r"\b(?:which|what) (?:local |ai )?models? (?:do (?:you|we|i) have|can (?:you|we|i) use|are available)\b",text)
                or len(words)==1):
            return "models"
        if words & {"teacher","teachers","teach","teaching","learn","learned","learning","lessons","trained","taught"}:
            return "learning"
        if words & {"limitations","limits","permission","permissions","approval","approvals","consent",
                    "confirmation","authorization","restrictions","restricted"}:
            return "limits"
        if text != "options" and words & {"tools","capabilities","strengths","abilities","features","functions","workflows",
                    "skills","options","harnesses"} and not words & {"project","its","repo","it","these","both"}:
            return "capabilities"
    if ask and "you" in words and words & {"do","help","offer","handle","support","able","capable"} and (
        words <= set("what sorts kinds kind types sort type things tasks jobs of are able capable to can could would do "
                     "help assist handle offer support you your me here locally on this machine for with else actually "
                     "right now today how show tell remind give an overview examples a few some".split())):
        return "capabilities"
    if re.fullmatch(r"(?:(?:show|tell|remind) me )?(?:what (?:else )?(?:(?:can|could|do|would) you|you can) "
                    r"(?:do|handle|help with|offer|support|work on)|how (?:can|could|do) you help(?: me)?|"
                    r"what are you (?:able to do|good at|capable of)|who are you|help me get started|"
                    r"tell me about yourself|help)(?: here| today| locally| right now| for me| with)?", text):
        return "capabilities"
    # No typo correction of identifiers or commands.
    if len(text) < 32 and max(SequenceMatcher(None,text,p).ratio() for p in
            ("what can you do","what can you do here","what are your capabilities")) >= .87:
        return "capabilities"
    return ""


KIND = r"(?:project|repository|repo|archive|zip(?: file)?|folder|directory|codebase)"
WORD = r"[\w][\w.-]{0,74}"
TARGET = (r"(?:(?:a|an|my|the|our|local) ){0,2}(?:(?P<kind>"+KIND+r") )?"
          r"(?:(?:named|called|titled) )?(?P<name>['\"][\w .-]{1,75}['\"]|"+WORD+r")"
          r"(?: (?P<suffix>"+KIND+r"))?")
LOCATION = (r"(?: somewhere)?(?: (?:in|under|on|among|within) (?:(?:any|one|all) of )?(?:my |the |our )?"
            r"(?:approved |local ){0,2}(?:folders|directories|files|locations|downloads|workspace|computer|laptop|disk|machine|drive))?"
            r"(?: around here| here| locally| instead| again| anywhere)?")
LOOKUP = (r"(?:(?:help me )?(?:find|locate|track down|look for|look up|search for|show me|check for|"
          r"pull up|hunt for|where (?:is|can i find|did i put)|i meant|i mean|switch to|go back to|back to|change to|i am looking for|"
          r"i'm looking for|is there|there is|do (?:we|i|you) have|i have|i've got|"
          r"do (?:my|our|the) (?:files|folders|downloads) (?:contain|include|have)|"
          r"which of (?:my|our|the) (?:approved |local ){0,2}(?:folders|directories|locations) (?:has|contains)) )")
TAIL = (r"(?:[., ]+(?:find|locate) (?:it|that))?(?:(?:[, .]+(?:and |then )?)(?:(?:tell me |explain |describe )?"
        r"what (?:it does|it is for|it is)|explain it|describe it|summari[sz]e (?:it|its purpose)))?")
NON_NAMES = set(("it its that this these those them here there something anything one other another different "
                 "alternative first second project repository repo folder files notes evidence tools imports "
                 "results me more what how why where you we i my the a an for status help options reasoning "
                 "test tests testing models capabilities they do can available new next plan tasks").split())


def target(text, active):
    # A local named-use request is a read-only discovery request, not an execution grant.
    m=re.fullmatch(r"(?i)(?:search )?(?:i (?:want|would like|need) to|help me) (?:make use of|use|understand|learn about) "+TARGET+
        r" (?:in|among|from) (?:my|our|the) (?:local )?(?:files|downloads|workspace|folders)(?:, (?:i (?:want|would like) (?:valence|you) to (?:be able to )?(?:use|understand) it))?",text)
    if m:
        name=m["name"].strip("'\" ")
        if name.casefold() not in NON_NAMES and re.fullmatch(r"\w[\w .-]*",name):
            return Reference("discover",name,medium="zip" if name.lower().endswith(".zip") else "",explicit=True)
    text = re.sub(r"(?i)^(?:(?:do you know |tell me )?where (.+?) is|where is (.+))$",
                  lambda m:"where is "+(m[1] or m[2]),text)
    match = re.fullmatch(LOOKUP + TARGET + LOCATION + TAIL, text, re.I)
    if not match:
        match = re.fullmatch(r"(?="+KIND+r" (?:named|called) )"+TARGET+LOCATION+TAIL, text, re.I)
    if match:
        name = match["name"].strip("'\" ")
        kind = (match["kind"] or match["suffix"] or "").lower()
        if name.lower() in NON_NAMES or not re.fullmatch(r"\w[\w .-]*",name):
            return
        if not kind and text.lower().startswith(("show me ", "look up ", "is there ", "i have ", "i've got ")):
            if not name.lower().endswith(".zip"):
                return
        medium = ("zip" if kind in {"zip","zip file","archive"} or name.lower().endswith(".zip")
                  else "folder" if kind in {"directory","folder"} else "")
        return Reference("discover",name,medium=medium,explicit=True)
    if active:
        # Resolve a named subject before any pronoun. A different name is a new lookup.
        for prefix,suffix in [(r"what (?:exactly )?does ",r" do"),(r"what is ",r" for"),
                              (r"(?:what is the )?(?:purpose|point|goal) of ",""),
                              (r"(?:tell me (?:more )?about|describe|summari[sz]e|explain) ","")]:
            m = re.fullmatch(prefix + TARGET + suffix, text, re.I)
            if m and m["name"].casefold() not in NON_NAMES:
                name = m["name"].strip("'\" ")
                if name.casefold() in {active["query"].casefold(),active["name"].casefold()}:
                    return Reference("describe",explicit=True)
                if m["kind"] or name[:1].isupper() or name.lower().endswith(".zip"):
                    return Reference("discover",name,explicit=True)
                return Reference("ambiguous")


def reference(raw, frame):
    cleaned = normalize(raw)
    text = cleaned.casefold()
    active = frame.get("project")

    # Allow exactly two clauses only when the second describes the SAME referent.
    # No action, second named target, or implicit approval can survive this composition.
    compound=re.fullmatch(r"(.{1,110})[.!?] +(.{1,80})",cleaned)
    if compound and re.fullmatch(r"(?i)(?:what (?:does (?:it|that|this)(?: (?:project|repo|archive|folder))? do|is (?:it|that|this)(?: (?:project|repo|archive|folder))? for)|(?:describe|explain|summari[sz]e) (?:it|that|this)(?: (?:project|repo|archive|folder))?)",compound[2]):
        first=reference(compound[1],frame)
        if first.topic in ("discover","resume","describe"):
            typed=re.search(r"\b(archive|folder)\b",compound[2],re.I)
            if typed:
                if first.topic=="discover":
                    medium=first.medium
                else:
                    rows=frame.get("project_history",[])
                    if first.option is not None:
                        chosen=rows[first.option] if first.option<len(rows) else {}
                    else:
                        item=active or {}
                        chosen=next((r for r in rows if r.get("pin")==item.get("pin")),frame)
                    medium=source_medium(chosen)
                if medium!={"archive":"zip", "folder":"folder"}[typed[1].casefold()]:
                    return Reference("ambiguous",explicit=True)
            return first
    selection=scoped_reference(cleaned,frame)
    if selection is not None:
        kind,index=selection
        return Reference(kind,option=index,explicit=True)
    # These are interrogative observations, not requests to start.
    if launch_status(text):
        if frame.get("preview") or frame.get("jobs"):
            return Reference("result",explicit=True)
        return Reference("ambiguous")
    # Metric follow-ups require a unique current job; don't infer a dataset or result.
    if re.fullmatch(r"(?:(?:what (?:is|was|were)|show me|give me|tell me) (?:the )?)?(?:mean|average|median|minimum|maximum|min|max|sum|total|count|range|standard deviation|variance)(?: (?:again|of (?:those|the) (?:numbers|values|results)))?",text):
        if len(frame.get("jobs",[]))==1:
            return Reference("result",explicit=True)
        if frame.get("preview"):
            return Reference("result",explicit=True)
        return Reference("ambiguous")
    words = set(re.findall(r"[\w'-]+", text))
    # Degree and politeness adverbs change emphasis, never identifiers or tool inputs.
    words -= {"please","actually","really","noticeably","significantly","exactly","generally","currently","roughly"}
    if text.endswith(" at all"):
        words -= {"at","all"}
    explicit = bool(words & {"project","repo","archive","folder","job","task","zip","repository"})
    if text.startswith(("find ", "locate ", "where is ", "i meant ", "switch to ", "i mean ")):
        if re.search(r"\b(?:and|or|versus|vs|then)\b",text) and not re.fullmatch(LOOKUP+TARGET+LOCATION+TAIL,text,re.I):
            return Reference("ambiguous")
    # The ambiguous-match frame contains no selected object or file access.
    if pending := frame.get("choices"):
        medium = ("zip" if words & {"zip","archive","compressed"} else
                  "folder" if words & {"directory","folder","uncompressed"} else "")
        if medium and words <= set("the use choose select pick meant i one zip archive file folder directory compressed uncompressed".split()):
            return Reference("discover",pending,medium=medium,explicit=True)
    if active and re.fullmatch(r"(?:what|how) (?:can|could|should|would) (?:we|i|you) (?:do|work|build|make|benefit) (?:with|from|using) (?:it|that|this|the project)(?: safely| locally| next)?",text):
        return Reference("proposal")
    if named := target(cleaned,active):
        return named
    if re.fullmatch(r"(?:what|which) (?:was|is|were) (?:our |my |the )?(?:last |current |previous )?(?:project|objective|task|job|focus|plan|we working on)",text):
        return Reference("resume",explicit=True)
    if not text or len(text)>180 or re.search(r"[;:/\\{}]|(?:\band then\b|\bthen\b)",text):
        return Reference()
    if re.search(r"\b(?:resume|continue|pick (?:it )?up|return to|back to|left off|where were we|"
                 r"where did we (?:stop|leave)|keep going|carry on|catch me up|recap)\b",text):
        if words <= set("please resume our continue from last previous where we were did leave off left stop stopped "
                        "before yesterday pick up on it this that return to back the task job review plan project work "
                        "conversation keep going carry with here there remind me catch recap about what doing can let's".split()):
            return Reference("resume",explicit=True)
        return Reference("ambiguous")
    if re.search(r"\bnext\b|where (?:do|should|can) we (?:go|start)|what now\b",text):
        if words <= set("what next do would you recommend suggest the best should is step steps move task now we work "
                        "on go from here there tackle try where start can for this that it project job our a direction focus prioritize plan proceed move forward".split()):
            return Reference("next",explicit=explicit)
    if re.search(r"\b(?:first|second|other|alternative|different|opposite|former|latter|switch)\b",text):
        if words <= set("the a an take pick try choose select use prefer want i let's go with for switch to change my mind option "
                        "approach approaches plan route idea one method instead first second other alternative different "
                        "opposite former latter strategy way please do".split()):
            option = 0 if words & {"first","former"} else 1 if words & {"second","latter"} else None
            return Reference("correct",option=option)
    if re.fullmatch(r"(?:try|test|check|do|give|go ahead with) (?:it|that|this|the)(?: a try| idea| plan| approach| check| option| out)?|go ahead|proceed",text):
        return Reference("trial")
    if words & {"better","faster","improve","improved","improvement","gains","gain","delta","baseline",
                "difference","worth","compare","changed"} and words & {"change","it","that","this","we","job","results","versions","much","difference","improvement","baseline","gains"}:
        if not words & {"make","nicer","salvaging","keeping","reusing","using","saving","borrowing","integrating","fix"}:
            if (re.match(r"^(?:how|did|was|is|has|have|what|compare|any|show|by)\b",text)
                and words <= set("how did was is has have what compare any show by me the those our these this it that now so far "
                                "in with a to since before after against much change changes results result job versions we "
                                "worth better faster improve improved improvement improvements gain gains delta baseline "
                                "difference changed make measured performance time from original previous run last two".split())):
                return Reference("measure",explicit=explicit)
    if re.fullmatch(r"(?:fix (?:it|that) and test it|status|results?)",text) or (
        re.match(r"^(?:how|what|which|why|where|did|is|was|has|show|give|any|check|tell)\b",text)
        and words & {"wrong","broke","failed","succeeded","happened","failure","fail","pass","passed","result","results",
                     "outcome","finish","finished","done","status","error","verified","ran","going","succeed","progress",
                     "complete","completed","work","go","turn","run","output"}
        and words <= set("how what which why where did does do is was are has show give any check tell me the a current latest "
                         "last for on that this it its job run task test tests checks check went wrong broke failed succeeded "
                         "happened failure fail pass passed result results outcome finish finished done status error verified "
                         "ran going succeed progress complete completed work go turn out yet so far get we see can i output".split())):
        return Reference("result",explicit=explicit)
    if words & {"incorporate","reuse","reusable","use","using","borrow","adapt","integrate","integration","leverage",
                "salvage","salvaging","reusing","borrowing","integrating","keeping","saving","fit","compatible","useful","repurpose"}:
        if words <= set("how what which can could would should is are does do i we you there of some any anything "
                        "useful parts pieces ideas features code into in to from here valence our system with locally safely "
                        "it its that this the project archive repo worth take incorporate reuse reusable use using borrow adapt "
                        "integrate integration leverage salvage salvaging reusing borrowing integrating keeping saving fit "
                        "compatible useful repurpose a good for us be make sense safely potential possibilities leverage benefit get out value from".split()):
            return Reference("proposal",explicit=explicit)
    if re.match(r"^(?:what|which|why|how|tell|explain|describe|summari[sz]e|give|show|more|and|remind|briefly|expand|say)\b",text):
        detail = words & {"purpose","goal","point","problem","solve","does","summary","summarize","summarise","describe","more",
                          "explain","inside","in","contain","contains","found","find","for","files","readme","about","details",
                          "tools","tooling","language","version","expand","used","meant","function","role","built","works","work"}
        if (detail or text in {"what is it","what is that","what is this"}) and words <= set(
                "what which why how tell explain describe summarize summarise give show more and remind briefly expand say "
                "me it its that this the a an in one sentence line short words simple terms plain english briefly again "
                "do does did is are you we have there used by about purpose goal point problem solve solving designed "
                "summary inside contain contains found find for files readme say says further details tools tooling language "
                "version on of project repository repo folder archive zip thing exactly main actually here just intended intended-purpose meant function role solve designed built make works work".split()):
            return Reference("describe",explicit=explicit)
    if (words & {"project","repo","repository","folder","archive","zip"} and words & {"other","different","another","instead"}
            or text.startswith(("i meant ", "i mean ", "switch to ", "find my project ", "locate my project "))):
        return Reference("ambiguous")
    return Reference()
