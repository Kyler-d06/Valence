"""SQLite control plane. Transactions never span adapter calls or Git."""
from contextlib import contextmanager, nullcontext
import json
from pathlib import Path
import re
import sqlite3

import fixture as fx
import escalation
import system_one
import code_factory
import team_profiles as teams
import code_workspace
import coding_controls as cc
from fixture import canonical, digest
import resources

EDGES = {
    None: {"queued"}, "queued": {"running", "held", "stale"},
    "running": {"held", "failed", "needs_review", "stale"},
    "held": {"queued", "stale"}, "needs_review": {"completed", "failed", "stale"},
    "failed": {"queued", "stale"}, "completed": {"stale"}, "stale": {"queued"}
}


class Conflict(Exception):
    pass


class Busy(Exception):
    pass


def inputs_for(profile):
    data = {"profile":profile,"contract":fx.CONTRACT}
    if profile.startswith("code_"):
        data["factory"] = code_factory.fingerprint(profile)
    return canonical(data)


def profile_for(inputs):
    try:
        data = json.loads(inputs)
    except (ValueError, RecursionError):
        return None
    if (type(data) is dict and type(data.get("profile")) is str
            and data["profile"] in fx.PROFILES and data.get("contract") == fx.CONTRACT
            and set(data) == ({"profile", "contract","factory"} if data["profile"].startswith("code_") else {"profile","contract","teams"} if data["profile"] in teams.PROFILES else {"profile","contract"})):
        return data["profile"]
    return None


def require(ok, message="Action no longer valid"):
    if not ok:
        raise Conflict(message)


def current(db, job, attempt):
    row = db.execute("""SELECT a.*,j.inputs FROM attempts a JOIN jobs j ON j.id=a.job_id
                        WHERE a.id=? AND j.id=? AND j.current=a.id""", (attempt, job)).fetchone()
    require(row, "Unknown or superseded attempt")
    return row


def move(db, attempt, state, reason, previous=None):
    row = db.execute("SELECT state FROM attempts WHERE id=?", (attempt,)).fetchone()
    old = row["state"] if previous is None else previous
    require(state in EDGES[old])
    rev = db.execute("INSERT INTO transitions(attempt_id,previous,state,reason) VALUES(?,?,?,?)",
                     (attempt, old, state, reason)).lastrowid
    db.execute("UPDATE attempts SET state=?,reason=?,revision=? WHERE id=?",
               (state, reason, rev, attempt))


def create_attempt(db, job, inputs, previous=None):
    profile = profile_for(inputs)
    require(profile, "Invalid fixture input · enqueue a new job")
    step = "execute" if profile == "quick" else "plan"
    aid = db.execute("INSERT INTO attempts(job_id,input_hash,step) VALUES(?,?,?)",
                     (job, digest(inputs.encode()), step)).lastrowid
    db.execute("UPDATE jobs SET current=? WHERE id=?", (aid, job))
    move(db, aid, "queued", "Explicit retry" if previous else "Enqueued", previous)
    return aid


def head(db):
    if db.execute("SELECT 1 FROM attempts WHERE state='running'").fetchone():
        return None
    row = db.execute("""SELECT a.id FROM attempts a JOIN jobs j ON j.current=a.id
                        WHERE state='queued' ORDER BY revision LIMIT 1""").fetchone()
    return row["id"] if row else None


def actions(row, first):
    match row["state"]:
        case "queued":
            return (["run"] if row["id"] == first else []) + ["hold"]
        case "held":
            return ["retry"] if row["reason"].startswith(("Interrupted worker","resource_wait: Time budget")) else ["resume"]
        case "failed" | "stale":
            return ["retry"]
        case "needs_review":
            return ["approve", "reject"]
    return []


def verifier_for(row, files):
    if profile_for(row["inputs"]) in teams.PROFILES:return teams.VERIFIER
    if code_factory.REGISTERED.get(profile_for(row["inputs"]),{}).get("mode")=="studio":
        return "coding.studio/1"
    return code_factory.VERIFIER if "package" in files else fx.VERIFIER


def envelope(row, files, result):
    return {"schema": fx.SCHEMA, "verifier": verifier_for(row,files), "job_id": row["job_id"],
            "attempt_id": row["id"], "input_hash": row["input_hash"],
            "files": files, "verification": result}


def evidence(db, root, row):
    """One byte snapshot for validation and display. Never replace an issued receipt."""
    aid = row["id"]
    receipt = db.execute("""SELECT r.*,i.reason AS stale,d.decision,d.at AS decided
        FROM receipts r LEFT JOIN invalidations i ON i.receipt_id=r.id
        LEFT JOIN decisions d ON d.receipt_id=r.id WHERE r.attempt_id=?""", (aid,)).fetchone()
    files = json.loads(row["files"])
    contents, error = fx.read_files(root, aid, files)
    if not error and "package" in contents and verifier_for(row,files)=="coding.studio/1":
        try:
            report=json.loads(contents["package"])
            if code_factory.studio.manifest(fx.folder_for(root,aid)/"repo")!=report["hashes"]:
                error="Staged project changed"
        except (ValueError,OSError,KeyError):
            error="Staged project unavailable"
    if digest(row["inputs"].encode()) != row["input_hash"]:
        error = "Job input changed"
    elif not profile_for(row["inputs"]):
        error = "Unsupported input contract"
    elif row["inputs"] != inputs_for(profile_for(row["inputs"])) or json.loads(row["inputs"]).get("factory")=="unavailable":
        error = "Factory inputs changed"
    if receipt:
        raw = receipt["envelope"]
        data = json.loads(raw)
        if data.get("schema") != fx.SCHEMA or data.get("verifier") != verifier_for(row,files):
            error = "Incompatible schema or verifier"
        elif (digest(raw.encode()) != receipt["id"] or data != envelope(row, files, data.get("verification"))
              or data.get("verification") not in ("pass", "fail")
              or not {"package" if "package" in files else "artifact", "diff", "log"} <= files.keys()):
            error = "Receipt binding mismatch"
        if receipt["stale"]:
            error = receipt["stale"]
        receipt = dict(receipt)
        receipt["envelope"] = data
        receipt["stale"] = error
    elif row["state"] in ("needs_review", "completed"):
        error = "Receipt missing"
    if error and row["state"] != "stale":
        if receipt:
            db.execute("INSERT OR IGNORE INTO invalidations(receipt_id,reason) VALUES(?,?)",
                       (receipt["id"], error))
        move(db, aid, "stale", error)
    return receipt, contents, error


def team_ledger_receipt(db,row):
    """Passive status: only recorded ledger metadata, never team sources/artifacts.

    An old passing decision is historical, not freshly verified. Do not change
    state on a passive view; explicit inspect/approve/run reuses evidence().
    """
    old=db.execute("""SELECT r.*,i.reason AS stale,d.decision,d.at AS decided
        FROM receipts r LEFT JOIN invalidations i ON i.receipt_id=r.id
        LEFT JOIN decisions d ON d.receipt_id=r.id WHERE r.attempt_id=?""",(row["id"],)).fetchone()
    if not old:return None
    r=dict(old)
    try:
        raw=r["envelope"];data=json.loads(raw)
        good=(type(data) is dict and digest(raw.encode())==r["id"] and
              digest(row["inputs"].encode())==row["input_hash"] and
              data.get("verification") in ("pass","fail") and
              data==envelope(row,json.loads(row["files"]),data.get("verification")))
    except (ValueError,KeyError,TypeError,AttributeError):
        data={};good=False
    r["envelope"]=data if type(data) is dict else {}
    r["ledger_binding_valid"]=good
    r["source_recheck_pending"]=True
    if not good and not r["stale"]:r["stale"]="Recorded ledger binding mismatch; recheck required"
    return r


def team_contents_for_view(contents):
    """Do not expose full per-case rows or CSV from the explicit local review."""
    contents=dict(contents)
    contents.pop("team_csv",None)
    if contents.get("package"):
        try:
            report=json.loads(contents["package"])
            if type(report) is not dict:raise ValueError("Invalid team report")
            report.pop("rows",None)
            contents["package"]=canonical(report)
        except (ValueError,TypeError):
            contents.pop("package",None)
    return contents


class Engine:
    def __init__(self, root, *, limits=None, probe=None, simulated_vram=None, adapter=fx.mock):
        self.root = Path(root).absolute()
        self.root.mkdir(parents=True, exist_ok=True)
        if self.root.resolve() != self.root:
            raise PermissionError("Redirected state directory")
        self.limits = {"ram": 256, "disk": 64, "vram": 512} | (limits or {})
        require(all(type(v) is int and v >= 0 for v in self.limits.values()), "Bad limits")
        self.probe, self.simulated_vram, self.adapter = probe, simulated_vram, adapter
        with self.db(init=True) as db:
            db.executescript(Path(__file__).with_name("schema.sql").read_text())
        try:
            with resources.reserve(self.root, "worker", "startup"), self.db() as db:
                for row in db.execute("SELECT id FROM attempts WHERE state='running'").fetchall():
                    resumable=db.execute("SELECT 1 FROM team_steps JOIN attempts ON aid=id WHERE aid=? AND step='execute'", (row["id"],)).fetchone()
                    move(db, row["id"], "held", "Interrupted team · resume checkpoint" if resumable else "Interrupted worker · retry required")
        except resources.Occupied:
            pass  # another live process owns this worker

    @contextmanager
    def db(self, init=False):
        db = sqlite3.connect(self.root / "queue.sqlite", timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA busy_timeout=5000")
            db.execute("PRAGMA foreign_keys=ON")
            if init:
                db.execute("PRAGMA journal_mode=WAL")
            else:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        except sqlite3.OperationalError as exc:
            if getattr(exc, "sqlite_errorcode", 0) & 255 in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise Busy("SQLite contention · try again") from exc
            raise
        finally:
            db.close()

    def meters(self):
        values = self.probe() if self.probe else resources.readings(self.root)
        if self.simulated_vram is not None:
            values = values | {"vram": self.simulated_vram}
        return values

    def register_panel(self, panel):
        require(type(panel) is dict and set(panel) == {"name", "title", "version"}
                and type(panel["version"]) is int and panel["version"] == 1
                and type(panel["name"]) is str and type(panel["title"]) is str
                and re.fullmatch("[a-z][a-z0-9_]{1,31}", panel["name"])
                and 0 < len(panel["title"]) <= 50, "Invalid panel declaration")
        with self.db() as db:
            require(db.execute("INSERT OR IGNORE INTO registry VALUES(?,'panel',1,?)",
                               (panel["name"], panel["title"])).rowcount, "Name reserved")

    def enqueue(self, profile, request_id):
        require(profile in fx.PROFILES and re.fullmatch("[a-f0-9]{32}", request_id), "Bad fixture or key")
        inputs = inputs_for(profile)
        with self.db() as db:
            old = db.execute("SELECT * FROM jobs WHERE request_id=?", (request_id,)).fetchone()
            if old:
                require(old["inputs"] == inputs, "Key reused with different inputs")
                return old["id"], db.execute("SELECT min(id) FROM attempts WHERE job_id=?",
                                              (old["id"],)).fetchone()[0]
            job = db.execute("INSERT INTO jobs(request_id,inputs) VALUES(?,?)",
                             (request_id, inputs)).lastrowid
            return job, create_attempt(db, job, inputs)

    def act(self, job, attempt, revision, action, receipt_id=None):
        with self.db() as db:
            row = current(db, job, attempt)
            require(row["revision"] == revision and action != "run" and action in actions(row, head(db)))
            if action == "retry":
                inputs = row["inputs"]
                if profile_for(inputs) and (profile_for(inputs).startswith("code_") or profile_for(inputs) in teams.PROFILES):
                    inputs = inputs_for(profile_for(inputs))
                    db.execute("UPDATE jobs SET inputs=? WHERE id=?", (inputs, job))
                return create_attempt(db, job, inputs, row["state"])
            receipt, _, error = evidence(db, self.root, row)
            if not error:
                if action in ("approve", "reject"):
                    require(receipt and receipt_id == receipt["id"]
                            and receipt["envelope"]["verification"] == "pass", "Exact passing receipt required")
                    db.execute("INSERT INTO decisions(receipt_id,decision) VALUES(?,?)", (receipt_id, action))
                    move(db, attempt, "completed" if action == "approve" else "failed",
                         "Approved locally" if action == "approve" else "Rejected locally")
                elif action == "hold":
                    move(db, attempt, "held", "Operator hold")
                else:
                    db.execute("delete from team_control where aid=?", (attempt,))
                    move(db, attempt, "queued", "Resumed")
        if error:  # invalidation must commit even when action is refused
            raise Conflict(error)
        return attempt

    def inspect_team(self,job,attempt,revision):
        with self.db() as db:
            row=current(db,job,attempt)
            require(row["revision"]==revision and row["state"]!="running"
                    and profile_for(row["inputs"]) in teams.PROFILES,
                    "Current non-running team attempt required")
            receipt,contents,error=evidence(db,self.root,row)
            fresh=current(db,job,attempt)
            return dict(job_id=job,attempt_id=attempt,revision=fresh["revision"],state=fresh["state"],
                        reason=fresh["reason"],receipt=receipt,contents=team_contents_for_view(contents),
                        team_source_recheck_pending=False,source_rechecked=True,error=error)

    def snapshot(self):
        code_factory.refresh()
        jobs = []
        with self.db() as db:
            for j in db.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall():
                attempts = []
                rows = db.execute("SELECT *,? AS inputs FROM attempts WHERE job_id=? ORDER BY id DESC",
                                  (j["inputs"], j["id"])).fetchall()
                for row in rows:
                    item = dict(row)
                    item["files"] = json.loads(row["files"])
                    item.pop("inputs")
                    is_team=profile_for(row["inputs"]) in teams.PROFILES
                    if is_team:
                        # GET /api/state is a passive ledger projection even for
                        # historical attempts. No source pins, artifact or suite read.
                        item.update(receipt=team_ledger_receipt(db,row),contents={},
                                    team_source_recheck_pending=True)
                    elif row["state"] != "running":
                        receipt, contents, error = evidence(db, self.root, row)
                        item.update(receipt=receipt, contents=contents)
                        if receipt:
                            review = db.execute("SELECT report FROM escalations WHERE receipt_id=?",
                                                (receipt["id"],)).fetchone()
                            if review:
                                item["escalation"] = json.loads(review["report"])
                        if error:
                            item.update(db.execute("SELECT state,reason,revision FROM attempts WHERE id=?",
                                                   (row["id"],)).fetchone())
                    history = db.execute("SELECT * FROM transitions WHERE attempt_id=? ORDER BY id",
                                         (row["id"],))
                    item["history"] = [dict(h) for h in history]
                    if code_workspace.metadata(profile_for(j["inputs"])) is not None:
                        folder=fx.folder_for(self.root,row["id"])
                        item["output_path"]=str(folder/"repo") if "package" in item["files"] else None
                        item["token_usage"]=cc.telemetry(folder)
                        item["creation"]=code_workspace.creation_path(j["id"],item)
                    if is_team:
                        item["progress"]=teams.progress(db,row["id"])
                    attempts.append(item)
                profile=profile_for(j["inputs"])
                jobs.append(dict(id=j["id"], profile=profile, attempts=attempts,
                                 coding=code_workspace.metadata(profile)))
            first = head(db)
            owner = None
            for job in jobs:
                a = job["attempts"][0]
                job["actions"] = actions(a, first) if job["profile"] else []
                if a["state"] == "running":
                    owner = a["id"]
            registry = [dict(r) for r in db.execute("SELECT * FROM registry ORDER BY name")]
            coding_projects=code_workspace.projects(db)
        return dict(jobs=jobs, teams=teams.summary(), profiles=fx.PROFILES.copy(), registry=registry, first=first, coding_projects=coding_projects,
                    resources=dict(values=self.meters(), limits=self.limits, worker=owner,
                                   gpu=resources.gpu_owner(self.root), slots=1,
                                   simulated=[k for k in self.limits if self.probe or
                                              (k == "vram" and self.simulated_vram is not None)]))

    def run_request(self, job, attempt, revision):
        """Replay the outcome of this queued revision, even after a later decision."""
        with self.db() as db:
            queued = db.execute("""SELECT t.id FROM transitions t JOIN attempts a ON a.id=t.attempt_id
                WHERE a.job_id=? AND a.id=? AND t.id=? AND t.state='queued'""",
                                (job, attempt, revision)).fetchone()
            require(queued, "Unknown queue revision")
            following = db.execute("""SELECT state FROM transitions WHERE attempt_id=? AND id>?
                ORDER BY id LIMIT 1""", (attempt, revision)).fetchone()
            if following:
                require(following["state"] == "running", "Queue revision superseded")
        if not following:
            self.run(job, attempt, revision)
        with self.db() as db:
            result = db.execute("""SELECT state,reason,id AS revision FROM transitions
                WHERE attempt_id=? AND id>? AND previous='running' ORDER BY id LIMIT 1""",
                                (attempt, revision)).fetchone()
            require(result, "Run in progress or queue revision superseded")
            return dict(result)

    def run(self, job=None, attempt=None, revision=None):
        """Return the addressed attempt, or None only for an empty queue."""
        require((job is None) == (attempt is None))
        try:
            with resources.reserve(self.root, "worker", "foreground"):
                with self.db() as db:
                    first = head(db)
                    if attempt is None:
                        if first is None:
                            require(not db.execute("SELECT 1 FROM attempts WHERE state='running'").fetchone(),
                                    "Worker interrupted · restart to reconcile")
                            return None
                        attempt = first
                        job = db.execute("SELECT job_id FROM attempts WHERE id=?", (attempt,)).fetchone()[0]
                    old = db.execute("SELECT * FROM attempts WHERE id=? AND job_id=?", (attempt, job)).fetchone()
                    require(old, "Unknown attempt")
                    if old["state"] != "queued":
                        if revision is not None:
                            require(old["state"] != "held" or old["reason"] != "Operator hold")
                        return attempt  # no new claim or adapter work on replay
                    row = current(db, job, attempt)
                    require(revision is None or revision == row["revision"])
                    require(attempt == first, "Run the FIFO head first")
                    move(db, attempt, "running", "Claimed by foreground worker")
                self._drive(job, attempt)
                return attempt
        except resources.Occupied as exc:
            raise Conflict("Worker occupied") from exc

    def _drive(self, job, attempt):
        while True:
            with self.db() as db:
                row = current(db, job, attempt)
                require(row["state"] == "running")
                receipt, contents, error = evidence(db, self.root, row)
                if error:
                    return
            profile = profile_for(row["inputs"])
            step = row["step"]
            coding = profile.startswith("code_") and step == "execute"
            gpu = (profile == "gpu" or coding) and step == "execute"
            slot = resources.reserve(self.root, "gpu", f"Attempt {attempt}") if gpu else nullcontext()
            try:
                with slot:
                    values, limits = self.meters(), self.limits
                    if coding:
                        values = values | {"vram":code_factory.models.free_vram()}
                        limits = limits | {"vram":max(7000,limits["vram"]),"ram":max(2048,limits["ram"])}
                    reason = resources.shortage(values, limits, gpu)
                    if not reason:
                        updates = self._step(row, profile, contents, receipt)
                        if step == "audit":
                            with self.db() as db:
                                bound, checked, error = evidence(db, self.root, current(db, job, attempt))
                                if error:
                                    return
                            report = None
                            if profile == "review":  # explicit historical demo only
                                report = escalation.review(self.root, bound, updates[2], checked["diff"],
                                                           True, self.meters, self.limits)
                            elif profile.startswith("code_") and bound["envelope"]["verification"] == "fail":
                                report = system_one.failure(self.root, bound, checked.get("log",""),
                                                            self.meters, self.limits)
            except code_factory.models.ResourceWait as exc:
                reason = "resource_wait: "+str(exc)
            except resources.Occupied:
                reason = "resource_wait: GPU slot occupied"
            except Exception as exc:
                with self.db() as db:
                    move(db, attempt, "failed", f"{step.title()} failed: {type(exc).__name__} {str(exc)[:200]}")
                return
            with self.db() as db:
                if reason:
                    move(db, attempt, "held", reason)
                    return
                files, issued, audit = updates
                next_step = (fx.STEPS + ("review",))[fx.STEPS.index(step) + 1]
                db.execute("UPDATE attempts SET files=?,step=?,audit=? WHERE id=?",
                           (canonical(files), next_step, audit, attempt))
                if issued:
                    raw = canonical(issued)
                    db.execute("INSERT INTO receipts VALUES(?,?,?)", (digest(raw.encode()), attempt, raw))
                if step == "audit":
                    if report:
                        db.execute("INSERT INTO escalations(receipt_id,report) VALUES(?,?)",
                                   (report["receipt_id"], canonical(report)))
                    bound, _, error = evidence(db, self.root, current(db, job, attempt))
                    if not error:
                        if bound["envelope"]["verification"] == "pass":
                            move(db, attempt, "needs_review", "Verification passed · review required")
                        else:
                            move(db, attempt, "failed", "CPU verification failed")
                            db.execute("UPDATE attempts SET step='verify' WHERE id=?", (attempt,))
                    return

    def _step(self, row, profile, contents, receipt):
        aid, step = row["id"], row["step"]
        files = json.loads(row["files"])
        issued = audit = None

        def call(**payload):
            return self.adapter(fx.Request(step, canonical(payload)))

        def store(kind, data):
            files[kind] = fx.record(self.root, aid, kind, data)

        if profile.startswith("code_"):
            outcome = code_factory.step(profile, step, self.root, aid, contents, store)
            if step == "verify":
                issued = envelope(row, files, outcome)
            if step == "audit":
                audit = outcome
            return files, issued, audit
        if step == "plan":
            plan = call(profile=profile)
            require(type(plan) is list and 3 <= len(plan) <= 5 and all(
                type(p) is dict and set(p) == {"step", "goal"} and p["step"] in fx.STEPS[1:]
                and type(p["goal"]) is str and 0 < len(p["goal"]) <= 120 for p in plan), "Invalid plan")
            store("plan", canonical(plan).encode())
        elif step == "execute":
            proposal = call(profile=profile, original=fx.BASE.decode())
            folder = fx.folder_for(self.root, aid)
            fx.checked(self.root, f"runs/{aid}/{fx.TARGET}")
            folder.mkdir(parents=True, exist_ok=True)
            artifact, patch = fx.execute(folder, proposal)
            store("artifact", artifact)
            store("diff", patch)
        elif step == "verify":
            # Only the trusted CPU implementation may issue verification.
            result = fx.mock(fx.Request(step, canonical({"actual": contents["artifact"]})))
            store("log", (f"execute   reported   write_greeting\n"
                          f"git       captured   {len(contents['diff'])} diff characters\n"
                          f"verify    {result:10} {fx.VERIFIER} · exact byte comparison\n").encode())
            issued = envelope(row, files, result)
        elif step == "audit":
            audit = call(diff=contents["diff"], receipt=receipt["envelope"])
            require(type(audit) is str and 0 < len(audit) <= 240, "Invalid audit")
        else:
            raise ValueError("Unknown step")
        return files, issued, audit
