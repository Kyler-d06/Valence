"""Inert, static team contracts and ledger-only controls.

Shared by native Engine state and the explicit team runtime. No lab imports,
datasets, receipt files, model registry mutation or worker initialization.
"""
import json

VERIFIER="teams.decisions/1"
MODELS=("2b","4b","9b","27b")
ARMS=["cpu"]+[m+"-"+t for m in MODELS for t in ("direct","schema","pair")]+["hybrid"]
OPTIONS=["cpu","matrix",*ARMS[1:]]
PROFILES={}
PROFILE_LABELS={key:f"Teams · {mode} · {minutes} min" for key,(mode,minutes) in PROFILES.items()}
CASE_COUNT=130

SPECS=[
 ('research','Researcher','Check a claim against pinned trial records','scout extractor skeptic writer','supported contradicted insufficient'),
 ('experiment','Experimenter','Compare equal-budget frozen trials','hypothesis designer runner critic','candidate baseline tie hold'),
 ('coding','Coding','Patch a copied function and replay regression checks','navigator planner implementer debugger reviewer','pass fail'),
 ('memory','Memory','Retrieve scoped revisions and lexical evidence','indexer retriever packer resolver','found missing stale ambiguous'),
 ('algorithm','Algorithm laboratory','Compare reference and candidate algorithms','designer optimizer timer critic','equivalent divergent'),
 ('model','Model laboratory','Check transfer gains with Meta-Prompting','selector designer analyst','review_accuracy_gain review_cost_gain no_proven_gain held_regression held_evidence_changed'),
 ('data','Data analyst','Normalize units and summarize grouped CSV data','cleaner analyst reviewer','valid outlier empty invalid'),
 ('desktop','Desktop','Rehearse UI safety checks on replay data','observer interpreter planner checker','ready blocked'),
 ('engineering','Engineering laboratory','Check numerical integration against analytic motion','designer simulator reviewer','pass fail invalid'),
 ('workflow','Workflow builder','Compile and run a research report graph','decomposer planner recovery','complete blocked invalid')]
REGISTRY={}
for key,name,purpose,roles,labels in SPECS:
    REGISTRY[key]=dict(name=name,purpose=purpose,labels=labels.split(),version=1,roles=[
        dict(id=key+'.'+role,inputs=key+'.packet/1',outputs=key+'.evidence/1',tools=[key],
             candidates=['cpu','2b','4b','9b','27b'],calls=2,completion_tokens=256,timeout_s=60,
             read='frozen fixtures and registered sources',write='attempt evidence only',
             verifier=key+'.grade/1',escalate='insufficient or malformed advisory only')
        for role in roles.split()])


def progress(db,aid):
    return dict(db.execute("""select count(*) done,coalesce(sum(ok),0) verified,
      coalesce(sum(seconds),0) seconds,case when count(tokens)=count(*) then coalesce(sum(tokens),0) end tokens,
      (select command from team_control where aid=?) command from team_steps where aid=?""",(aid,aid)).fetchone())

def stop(engine,aid,command):
    from engine import require
    with engine.db() as db:
        row=db.execute('select * from attempts a join jobs j on j.current=a.id where a.id=?',(aid,)).fetchone()
        require(row and row['state']=='running' and row['step']=='execute'
                and json.loads(row['inputs'])['profile'] in PROFILES and command in ('pause','stop'),'No active team trial')
        db.execute("insert or replace into team_control values (?,?)",(aid,command))
    return dict(job_id=row['job_id'],attempt_id=aid)


def summary():
    return dict(registry={},options=[],count=0,arms=0)
