CREATE TABLE aoi_meta (
    id INTEGER PRIMARY KEY CHECK(id = 1),
    revision INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 0 CHECK(enabled IN (0,1)),
    learn INTEGER NOT NULL DEFAULT 1 CHECK(learn IN (0,1)),
    apply INTEGER NOT NULL DEFAULT 0 CHECK(apply IN (0,1)),
    retain_full INTEGER NOT NULL DEFAULT 0 CHECK(retain_full IN (0,1)),
    retain_days INTEGER NOT NULL DEFAULT 90 CHECK(retain_days BETWEEN 7 AND 365),
    external_examples INTEGER NOT NULL DEFAULT 0 CHECK(external_examples IN (0,1)),
    last_learned TEXT,
    last_injection TEXT
);
INSERT INTO aoi_meta(id) VALUES (1);
CREATE TABLE source_grants (
    namespace TEXT PRIMARY KEY CHECK(length(namespace) BETWEEN 1 AND 240),
    revision INTEGER NOT NULL DEFAULT 1,
    allow_local INTEGER NOT NULL DEFAULT 1 CHECK(allow_local IN (0,1)),
    allow_cloud INTEGER NOT NULL DEFAULT 0 CHECK(allow_cloud IN (0,1)),
    allow_generalize INTEGER NOT NULL DEFAULT 0 CHECK(allow_generalize IN (0,1)),
    project_id TEXT
);
CREATE TABLE optimization_events (
    id INTEGER PRIMARY KEY,
    event_uid TEXT NOT NULL UNIQUE,
    optimization_group_id TEXT NOT NULL CHECK(length(optimization_group_id) > 0),
    source_origin TEXT NOT NULL CHECK(source_origin IN ('live_optimize','legacy_history','imported_chat','manual_curated')),
    source_namespace TEXT NOT NULL REFERENCES source_grants(namespace) ON DELETE CASCADE,
    source_event_id TEXT NOT NULL,
    occurred_at TEXT,
    event_date TEXT,
    imported_at TEXT NOT NULL,
    timestamp_quality TEXT NOT NULL CHECK(timestamp_quality IN ('trusted','unknown')),
    scenario_id TEXT CHECK(scenario_id IN ('development','everyday','learning','writing','work')),
    depth TEXT CHECK(depth IN ('quick','deep')),
    project_id TEXT,
    target_ai TEXT,
    author_kind TEXT NOT NULL CHECK(author_kind IN ('human_verified','ai','automated','unknown')),
    provenance TEXT NOT NULL,
    user_raw_input TEXT,
    ai_selected_output TEXT,
    user_final_text TEXT,
    regen_feedback TEXT,
    candidates_json TEXT NOT NULL,
    selected_candidate_id TEXT,
    action_kind TEXT NOT NULL,
    action_outcome TEXT NOT NULL,
    signal_type TEXT NOT NULL CHECK(signal_type IN ('raw_only','unmodified_accept','user_edited','regen_feedback','rejected','candidate_choice','observed')),
    features_json TEXT NOT NULL,
    diff_summary TEXT,
    distance_version TEXT,
    retention TEXT NOT NULL CHECK(retention IN ('minimal','full')),
    grant_revision INTEGER NOT NULL,
    content_version INTEGER NOT NULL DEFAULT 1,
    allow_cloud_learning INTEGER NOT NULL DEFAULT 0 CHECK(allow_cloud_learning IN (0,1)),
    local_status TEXT NOT NULL DEFAULT 'pending' CHECK(local_status IN ('pending','done','skipped')),
    distill_status TEXT NOT NULL DEFAULT 'pending' CHECK(distill_status IN ('pending','claimed','done','skipped','quarantined')),
    claimed_job_id TEXT REFERENCES learning_jobs(id) ON DELETE SET NULL,
    UNIQUE(source_namespace,source_event_id),
    CHECK(event_date IS NULL OR (occurred_at IS NOT NULL AND timestamp_quality = 'trusted')),
    CHECK(user_final_text IS NULL OR (signal_type='user_edited' AND author_kind='human_verified')),
    CHECK(regen_feedback IS NULL OR (signal_type='regen_feedback' AND author_kind='human_verified'))
);
CREATE INDEX events_local_pending ON optimization_events(local_status,id);
CREATE INDEX events_distill ON optimization_events(distill_status,allow_cloud_learning,event_date,id);
CREATE INDEX events_scope ON optimization_events(project_id,target_ai,scenario_id,event_date);
CREATE INDEX events_group ON optimization_events(optimization_group_id,event_date);
CREATE INDEX events_retention ON optimization_events(imported_at);
CREATE TABLE preference_rules (
    id INTEGER PRIMARY KEY,
    rule_uid TEXT NOT NULL UNIQUE,
    scope_type TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    scenario_id TEXT CHECK(scenario_id IN ('development','everyday','learning','writing','work')),
    project_id TEXT,
    target_ai TEXT,
    category TEXT NOT NULL CHECK(category IN ('tone','structure','language','constraint','formatting')),
    rule_text TEXT NOT NULL CHECK(length(rule_text)>0),
    normalized_text TEXT NOT NULL CHECK(length(normalized_text)>0),
    normalize_version INTEGER NOT NULL DEFAULT 1,
    version INTEGER NOT NULL DEFAULT 1,
    source TEXT NOT NULL CHECK(source IN ('auto','manual')),
    status TEXT NOT NULL CHECK(status IN ('candidate','active','deprecated')),
    is_pinned INTEGER NOT NULL DEFAULT 0 CHECK(is_pinned IN (0,1)),
    conflict_hold INTEGER NOT NULL DEFAULT 0 CHECK(conflict_hold IN (0,1)),
    user_paused INTEGER NOT NULL DEFAULT 0 CHECK(user_paused IN (0,1)),
    polarity INTEGER NOT NULL DEFAULT 1 CHECK(polarity IN (-1,1)),
    topic TEXT NOT NULL,
    allow_send INTEGER NOT NULL DEFAULT 0 CHECK(allow_send IN (0,1)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    activated_at TEXT,
    UNIQUE(scope_key,category,normalized_text),
    CHECK(
         (scope_type='global' AND scope_key='global' AND scenario_id IS NULL AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='scenario' AND scenario_id IS NOT NULL AND scope_key='scenario:'||scenario_id AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='project' AND length(coalesce(project_id,''))>0 AND scope_key='project:'||project_id AND scenario_id IS NULL AND target_ai IS NULL)
      OR (scope_type='target_ai' AND length(coalesce(target_ai,''))>0 AND scope_key='target_ai:'||target_ai AND scenario_id IS NULL AND project_id IS NULL)
    )
);
CREATE INDEX rules_scope ON preference_rules(scope_key,status,conflict_hold,user_paused);
CREATE TABLE rule_evidence (
    rule_id INTEGER NOT NULL REFERENCES preference_rules(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES optimization_events(id) ON DELETE CASCADE,
    polarity TEXT NOT NULL CHECK(polarity IN ('support','contradict')),
    evidence_type TEXT NOT NULL,
    source_field TEXT NOT NULL,
    source_excerpt TEXT NOT NULL,
    evidence_grade TEXT NOT NULL CHECK(evidence_grade IN ('qualified','auxiliary')),
    PRIMARY KEY(rule_id,event_id)
);
CREATE INDEX evidence_by_event ON rule_evidence(event_id);
CREATE TABLE learning_jobs (
    id TEXT PRIMARY KEY,
    job_type TEXT NOT NULL CHECK(job_type IN ('idle_batch','manual_now','history_import')),
    status TEXT NOT NULL CHECK(status IN ('claimed','sending','done','failed','validation_rejected','cancelled','uncertain')),
    lease_token TEXT NOT NULL,
    lease_until TEXT NOT NULL,
    attempt INTEGER NOT NULL,
    next_retry TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    model_id TEXT,
    provider TEXT,
    auth_revision INTEGER NOT NULL,
    inputs_hash TEXT NOT NULL,
    rule_snapshot TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    cost_micros INTEGER,
    reserved_tokens INTEGER NOT NULL DEFAULT 0,
    reserved_micros INTEGER NOT NULL DEFAULT 0,
    attempts_reserved INTEGER NOT NULL DEFAULT 1,
    error_code TEXT
);
CREATE INDEX jobs_leases ON learning_jobs(status,lease_until);
CREATE TABLE learning_job_events (
    job_id TEXT NOT NULL REFERENCES learning_jobs(id) ON DELETE CASCADE,
    event_id INTEGER NOT NULL REFERENCES optimization_events(id) ON DELETE CASCADE,
    snapshot_hash TEXT NOT NULL,
    PRIMARY KEY(job_id,event_id)
);
CREATE INDEX members_by_event ON learning_job_events(event_id);
CREATE TABLE suppressed_rules (
    id TEXT PRIMARY KEY,
    scope_type TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    scenario_id TEXT CHECK(scenario_id IN ('development','everyday','learning','writing','work')),
    project_id TEXT,
    target_ai TEXT,
    category TEXT NOT NULL CHECK(category IN ('tone','structure','language','constraint','formatting')),
    normalized_text TEXT NOT NULL,
    normalize_version INTEGER NOT NULL DEFAULT 1,
    topic TEXT NOT NULL,
    polarity INTEGER NOT NULL CHECK(polarity IN (-1,1)),
    reason_code TEXT,
    created_at TEXT NOT NULL,
    withdrawn INTEGER NOT NULL DEFAULT 0 CHECK(withdrawn IN (0,1)),
    UNIQUE(scope_key,category,normalized_text),
    CHECK(
         (scope_type='global' AND scope_key='global' AND scenario_id IS NULL AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='scenario' AND scenario_id IS NOT NULL AND scope_key='scenario:'||scenario_id AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='project' AND length(coalesce(project_id,''))>0 AND scope_key='project:'||project_id AND scenario_id IS NULL AND target_ai IS NULL)
      OR (scope_type='target_ai' AND length(coalesce(target_ai,''))>0 AND scope_key='target_ai:'||target_ai AND scenario_id IS NULL AND project_id IS NULL)
    )
);
CREATE TABLE few_shot_examples (
    id INTEGER PRIMARY KEY,
    example_uid TEXT NOT NULL UNIQUE,
    event_id INTEGER REFERENCES optimization_events(id) ON DELETE CASCADE,
    curated_source TEXT,
    scope_type TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    scenario_id TEXT CHECK(scenario_id IN ('development','everyday','learning','writing','work')),
    project_id TEXT,
    target_ai TEXT,
    author_kind TEXT NOT NULL CHECK(author_kind='human_verified'),
    user_raw_input TEXT NOT NULL,
    ideal_output TEXT NOT NULL,
    edited_delta_summary TEXT NOT NULL,
    search_text TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 1,
    allow_external_send INTEGER NOT NULL DEFAULT 0 CHECK(allow_external_send IN (0,1)),
    auth_revision INTEGER NOT NULL,
    disabled INTEGER NOT NULL DEFAULT 0 CHECK(disabled IN (0,1)),
    expires_at TEXT NOT NULL,
    CHECK((event_id IS NULL) <> (curated_source IS NULL)),
    CHECK(
         (scope_type='global' AND scope_key='global' AND scenario_id IS NULL AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='scenario' AND scenario_id IS NOT NULL AND scope_key='scenario:'||scenario_id AND project_id IS NULL AND target_ai IS NULL)
      OR (scope_type='project' AND length(coalesce(project_id,''))>0 AND scope_key='project:'||project_id AND scenario_id IS NULL AND target_ai IS NULL)
      OR (scope_type='target_ai' AND length(coalesce(target_ai,''))>0 AND scope_key='target_ai:'||target_ai AND scenario_id IS NULL AND project_id IS NULL)
    )
);
CREATE INDEX examples_scope ON few_shot_examples(scope_key,disabled,allow_external_send,expires_at);
CREATE INDEX examples_by_event ON few_shot_examples(event_id);
