"""Transactional Memory Center operations and opt-in idle scheduling."""

from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
import sqlite3
from threading import Event as ThreadEvent, Lock, Thread
import time
from uuid import uuid4

from .adaptation import add_example, discover_personal
from .evidence import LIVE, PRIVATE, UNTRUSTED
from .learning import VOCABULARY, directions, forget, govern, learn, normalize, qualifying_groups, remove_source
from .semantic import authorize, authorize_source, claim, entered_policy, pause, recover, run
from .store import json_text, now


DEFAULTS = {"enabled":0,"learn":1,"apply":0,"retain_full":0,"retain_days":90,"external_examples":0,
            "target_ai":None,"learn_selected":0,"learn_attested":0,"cloud_selected":0,
            "local_time_assumed":0,"personal_examples":0,"personal_send":0}


class Memory:
    def __init__(self, store, evidence, provider, *, idle_semantic=True):
        self.idle_semantic = idle_semantic
        self.store, self.evidence, self.provider = store, evidence, provider
        self._clock = time.monotonic
        self._activity = self._clock()
        self._running = 0
        self._lock = Lock()
        self._stop = ThreadEvent()
        self._worker = None

    def activity(self, delta):
        with self._lock:
            self._running += delta
            self._activity = self._clock()

    def startup(self):
        if self.store.path.is_file():
            self.start_idle()

    def start_idle(self):
        with self._lock:
            if self._worker is None or not self._worker.is_alive():
                self._worker = Thread(target=self._idle, name="aoi-idle",daemon=True)
                self._worker.start()

    def stop(self):
        self._stop.set()

    def _idle(self):
        try:
            recover(self.store)
        except (OSError,sqlite3.Error):
            return
        self.evidence.refresh()
        while not self._stop.wait(15):
            with self._lock:
                ready = not self._running and self._clock()-self._activity>=60
            if ready and self.evidence.active:
                try:
                    self.prune()
                    self.learn_now(semantic=self.idle_semantic, kind="idle_batch")
                except (OSError,sqlite3.Error,ValueError):
                    self.evidence.status = "learning_unavailable"

    def configure(self, **values):
        policy = self.store.configure(**values)
        self.evidence.refresh()
        if policy["enabled"]:
            self.start_idle()
        return policy

    def digest(self):
        if not self.store.path.is_file():
            return {"policy": dict(DEFAULTS),"rules":[],"sources":[],"examples":[],"suppressed":[],
                    "tokens":0,"cost":0,"jobs":0,"pending":0,"semantic":{},"uncertain":0,
                    "live_revoked":False}
        with self.store.read(timeout=.05) as db:
            policy = dict(db.execute("SELECT * FROM aoi_meta WHERE id=1").fetchone())
            live = db.execute("SELECT allow_local FROM source_grants WHERE namespace=?", (LIVE,)).fetchone()
            live_revoked = bool(live and not live["allow_local"])
            rules = []
            for row in db.execute("SELECT * FROM preference_rules ORDER BY status='active' DESC,id LIMIT 300"):
                groups = qualifying_groups(db,row["id"],now())
                support = [group for group in groups if group["polarity"]=="support"]
                rules.append({**dict(row),"groups":len(support),"days":len({g["day"] for g in support if g["day"]}),
                              "opposed":sum(g["polarity"]!="support" for g in groups)})
            sources = [dict(row) for row in db.execute("""SELECT g.namespace,g.allow_cloud,g.project_id,
                       count(e.id) events,min(e.event_date) oldest,max(e.event_date) newest FROM source_grants g
                       JOIN optimization_events e ON e.source_namespace=g.namespace GROUP BY g.namespace""")]
            shots = [dict(row) for row in db.execute("SELECT * FROM few_shot_examples ORDER BY id LIMIT 150")]
            suppressed = [dict(row) for row in db.execute("SELECT * FROM suppressed_rules WHERE withdrawn=0 LIMIT 150")]
            audit = db.execute("""SELECT coalesce(sum(input_tokens+output_tokens),0),coalesce(sum(cost_micros),0),
                                  count(*), coalesce(sum(status='uncertain'),0),
                                  coalesce(sum(status IN ('claimed','sending')),0) FROM learning_jobs""").fetchone()
            sem = dict(entered_policy(db))
            recent = db.execute("SELECT status,error_code FROM learning_jobs ORDER BY created_at DESC LIMIT 1").fetchone()
            sem["recent_status"] = recent["status"] if recent else None
        return {"policy":policy,"rules":rules,"sources":sources,"examples":shots,"suppressed":suppressed,
                "tokens":audit[0],"cost":audit[1],"jobs":audit[2],"uncertain":audit[3],"pending":audit[4],"semantic":sem,
                "live_revoked":live_revoked}

    def busy_or_stopped(self, idle):
        with self._lock:
            return self._stop.is_set() or (idle and bool(self._running))

    def learn_now(self, *, semantic=False, kind="manual_now"):
        if not self.evidence.active:
            return False
        for _ in range(20):
            if learn(self.store,limit=120)<120:
                break
        if semantic:
            lease = claim(self.store,kind=kind)
            if lease:
                return run(self.store,lease,self.provider,stop=lambda:self.busy_or_stopped(kind=="idle_batch"))
        return True

    def import_batch(self, batch, project=None, generalize=False):
        count = batch.commit(self.store,project_id=project,allow_generalize=generalize)
        self.learn_now()
        return count

    def rule_edit(self, text, target, selected=None):
        text = text.strip()
        if not 0<len(text)<=200 or PRIVATE.search(text) or UNTRUSTED.search(text):
            raise ValueError("rule_text")
        pairs = directions(text)
        topic, sign = pairs[0] if len(pairs)==1 else ("manual",1)
        category = VOCABULARY[topic].category if topic in VOCABULARY else "formatting"
        at = now()
        with self.store.write() as db:
            if selected is None:
                db.execute("""INSERT INTO preference_rules(rule_uid,scope_type,scope_key,scenario_id,project_id,target_ai,
                           category,rule_text,normalized_text,source,status,topic,polarity,allow_send,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?,'manual','active',?,?,1,?,?)""",
                           (uuid4().hex,*target,category,text,normalize(text),topic,sign,at,at))
            else:
                db.execute("""UPDATE preference_rules SET rule_text=?,normalized_text=?,topic=?,polarity=?,category=?,
                              source='manual',status='active',conflict_hold=0,version=version+1,updated_at=?
                              WHERE id=?""", (text,normalize(text),topic,sign,category,at,selected))
                db.execute("DELETE FROM rule_evidence WHERE rule_id=?",(selected,))
            govern(db,at)
            db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        self.evidence.refresh()

    def rule_action(self, rule, operation):
        if operation in ("forget","delete"):
            forget(self.store,rule,suppress=operation=="forget")
        elif operation in ("pin","pause","restore"):
            with self.store.write() as db:
                if operation=="pin":
                    db.execute("UPDATE preference_rules SET is_pinned=1-is_pinned,version=version+1 WHERE id=?",(rule,))
                else:
                    db.execute("UPDATE preference_rules SET user_paused=?,version=version+1 WHERE id=?",
                               (operation=="pause",rule))
                govern(db)
                db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        else:
            raise ValueError("rule_operation")
        self.evidence.refresh()

    def allow_relearn(self, uid):
        with self.store.write() as db:
            db.execute("UPDATE suppressed_rules SET withdrawn=1 WHERE id=?",(uid,))
            db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        self.evidence.refresh()

    def evidence_for(self, rule):
        with self.store.read(timeout=.05) as db:
            return [dict(row) for row in db.execute("""SELECT r.polarity,r.source_field,r.source_excerpt,
                    e.source_origin,e.event_date FROM rule_evidence r JOIN optimization_events e ON e.id=r.event_id
                    WHERE r.rule_id=? ORDER BY e.id DESC LIMIT 40""",(rule,))]

    def revoke(self, namespace):
        remove_source(self.store,namespace)
        self.evidence.refresh()

    def resume_local(self):
        with self.store.write() as db:
            policy = db.execute("SELECT enabled FROM aoi_meta WHERE id=1").fetchone()
            grant = db.execute("SELECT allow_local FROM source_grants WHERE namespace=?", (LIVE,)).fetchone()
            if not policy or not policy["enabled"]:
                raise ValueError("memory_disabled")
            if not grant or grant["allow_local"]:
                raise ValueError("source_unavailable")
            if db.execute("SELECT 1 FROM optimization_events WHERE source_namespace=? LIMIT 1", (LIVE,)).fetchone():
                raise ValueError("source_has_events")
            db.execute("""UPDATE source_grants SET allow_local=1,allow_generalize=0,allow_cloud=0,
                          revision=revision+1 WHERE namespace=? AND allow_local=0""", (LIVE,))
            db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        self.evidence.refresh()
        return True

    def authorize_semantic(self, **values):
        authorize(self.store,**values)
        self.evidence.refresh()
        self.start_idle()

    def pause_semantic(self):
        pause(self.store)
        self.evidence.refresh()

    def permit_source(self, namespace, permit):
        authorize_source(self.store,namespace,permit)
        self.evidence.refresh()

    def create_example(self, template, target, permit=False, event_id=None):
        """A curated template, or a real verified edit when one is named.

        A personal example is only ever built from the user's own confirmed edit; the
        template stays a separate cold-start reference and is never used to stand in for
        real text.
        """
        example = add_example(self.store,template,target,permit=permit,event_id=event_id)
        self.evidence.refresh()
        return example

    def discover_examples(self, *, permit=None, limit=4):
        """Turn qualifying verified edits into personal examples, once each.

        `permit=None` means "follow the stored personal_send authorization", which is what
        the background scheduler uses. A caller may only narrow it.
        """
        created = discover_personal(self.store,permit=permit,limit=limit)
        if created:
            self.evidence.refresh()
        return created

    def delete_example(self, uid):
        with self.store.write() as db:
            row = db.execute("SELECT example_uid FROM few_shot_examples WHERE example_uid=?",(uid,)).fetchone()
            db.execute("DELETE FROM few_shot_examples WHERE example_uid=?",(uid,))
            if row and str(row["example_uid"]).startswith("personal:"):
                # Remember the deletion, otherwise the next discovery pass recreates it.
                db.execute("""INSERT OR REPLACE INTO example_tombstones(content_key,deleted_at)
                              VALUES(?,?)""",(row["example_uid"],now()))
            db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        self.evidence.refresh()

    def prune(self):
        with self.store.write() as db:
            policy = db.execute("SELECT enabled,retain_days FROM aoi_meta WHERE id=1").fetchone()
            if not policy["enabled"]:
                return 0
            at = now()
            cutoff = (datetime.fromisoformat(at)-timedelta(days=policy["retain_days"])).isoformat()
            removed = db.execute("DELETE FROM optimization_events WHERE imported_at<?",(cutoff,)).rowcount
            removed += db.execute("DELETE FROM few_shot_examples WHERE expires_at<=?",(at,)).rowcount
            if removed:
                govern(db,at)
                db.execute("UPDATE aoi_meta SET revision=revision+1 WHERE id=1")
        if removed:
            self.evidence.refresh()
        return removed

    def clear(self):
        if not self.store.path.is_file():
            return
        with self.store.write() as db:
            db.execute("PRAGMA secure_delete=ON")
            for table in ("few_shot_examples","learning_jobs","suppressed_rules","preference_rules","source_grants"):
                db.execute(f"DELETE FROM {table}")
            db.execute("UPDATE semantic_policy SET enabled=0,model_id=NULL,request_limit=0,token_limit=0,cost_limit=0,input_price=0,output_price=0")
            db.execute("""UPDATE aoi_meta SET enabled=0,learn=1,apply=0,retain_full=0,retain_days=90,external_examples=0,
                          target_ai=NULL,last_learned=NULL,last_injection=NULL,revision=revision+1 WHERE id=1""")
        self.evidence.refresh()
        try:
            with closing(self.store._connection(timeout=.015)) as db:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.Error:
            pass

    def export(self, path):
        document = self.digest()
        path = Path(path)
        with path.open("x",encoding="utf-8") as stream:
            stream.write(json_text({"schema_version":1,"rules":[
                {key:row[key] for key in ("scope_key","category","rule_text","status","version")}
                for row in document["rules"]]}))
