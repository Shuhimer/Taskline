CREATE TABLE IF NOT EXISTS users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    email text UNIQUE NOT NULL,
    password_hash text
);

-- External-only accounts authenticate through the configured identity provider.
ALTER TABLE users ALTER COLUMN password_hash DROP NOT NULL;

CREATE TABLE IF NOT EXISTS external_identities (
    issuer text NOT NULL,
    subject text NOT NULL,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    PRIMARY KEY (issuer, subject),
    UNIQUE (user_id, issuer)
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '7 days'
);

CREATE TABLE IF NOT EXISTS api_tokens (
    user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token_hash text UNIQUE NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '90 days'
);

ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS scope text NOT NULL DEFAULT 'write' CHECK (scope IN ('read','write'));
ALTER TABLE api_tokens ADD COLUMN IF NOT EXISTS allowed_tools text[] CHECK (cardinality(allowed_tools)>0);

CREATE TABLE IF NOT EXISTS agent_executions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    channel text NOT NULL CHECK (channel IN ('agent','mcp')),
    tool text NOT NULL,
    project_id bigint,
    status integer NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_executions_recent ON agent_executions(created_at DESC,id DESC);
CREATE INDEX IF NOT EXISTS agent_executions_actor ON agent_executions(user_id,created_at DESC,id DESC);

CREATE TABLE IF NOT EXISTS projects (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    description text NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS project_relations (
    parent_project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    child_project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (parent_project_id, child_project_id),
    CONSTRAINT project_relations_distinct_projects CHECK (parent_project_id <> child_project_id)
);
CREATE INDEX IF NOT EXISTS project_relations_child ON project_relations (child_project_id, parent_project_id);

-- A write lock serializes graph changes and raises a serialization error on a stale repeatable-read snapshot.
CREATE TABLE IF NOT EXISTS project_relation_guard (
    singleton boolean PRIMARY KEY CHECK (singleton)
);
INSERT INTO project_relation_guard (singleton) VALUES (true) ON CONFLICT DO NOTHING;

CREATE OR REPLACE FUNCTION taskline_lock_project_relations() RETURNS void
LANGUAGE sql VOLATILE AS $$
    UPDATE project_relation_guard SET singleton=true WHERE singleton
$$;

CREATE OR REPLACE FUNCTION taskline_lock_project_relation_writes() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    PERFORM taskline_lock_project_relations();
    RETURN NULL;
END $$;

CREATE OR REPLACE TRIGGER lock_project_relation_writes BEFORE INSERT OR UPDATE OF parent_project_id,child_project_id
ON project_relations FOR EACH STATEMENT EXECUTE FUNCTION taskline_lock_project_relation_writes();

CREATE OR REPLACE FUNCTION taskline_check_project_relation_cycle() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        WITH RECURSIVE descendants(id) AS (
            SELECT NEW.child_project_id
            UNION
            SELECT r.child_project_id FROM project_relations r JOIN descendants d ON r.parent_project_id=d.id
        )
        SELECT 1 FROM descendants WHERE id=NEW.parent_project_id
    ) THEN
        RAISE EXCEPTION 'Project relationships cannot form a cycle.'
            USING ERRCODE='check_violation', CONSTRAINT='project_relations_acyclic';
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE TRIGGER check_project_relation_cycle AFTER INSERT OR UPDATE OF parent_project_id,child_project_id
ON project_relations FOR EACH ROW EXECUTE FUNCTION taskline_check_project_relation_cycle();

-- Short-lived request leases also cover stateless clients and survive history resets.
CREATE TABLE IF NOT EXISTS agent_requests (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    heartbeat_at timestamptz DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_requests_user ON agent_requests (user_id, created_at);

CREATE TABLE IF NOT EXISTS agent_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id bigint REFERENCES projects(id) ON DELETE CASCADE,
    role text NOT NULL CHECK (role IN ('user', 'assistant')),
    content text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS agent_history_scope ON agent_history (user_id, project_id, created_at, id);
CREATE INDEX IF NOT EXISTS agent_history_expiry ON agent_history (created_at);

CREATE TABLE IF NOT EXISTS tasks (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    parent_id bigint,
    title text NOT NULL,
    description text NOT NULL DEFAULT '',
    priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ('high', 'normal', 'low')),
    status text NOT NULL DEFAULT 'todo' CHECK (status IN ('todo', 'doing', 'done', 'rejected')),
    assignee_id bigint REFERENCES users(id),
    CHECK ((status IN ('todo', 'rejected')) = (assignee_id IS NULL)),
    UNIQUE (project_id, id),
    FOREIGN KEY (project_id, parent_id) REFERENCES tasks(project_id, id)
);

ALTER TABLE tasks
    ADD COLUMN IF NOT EXISTS planned_start date,
    ADD COLUMN IF NOT EXISTS due_date date,
    ADD COLUMN IF NOT EXISTS started_at timestamptz,
    ADD COLUMN IF NOT EXISTS ended_at timestamptz;

CREATE INDEX IF NOT EXISTS tasks_project_parent ON tasks (project_id, parent_id);
-- IDs are global, so recursive cross-project-safe lookups can index parent_id directly.
CREATE INDEX IF NOT EXISTS tasks_parent_id ON tasks (parent_id);

CREATE TABLE IF NOT EXISTS task_comments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id bigint NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    author_id bigint NOT NULL REFERENCES users(id),
    body text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS task_attachments (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    task_id bigint NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    uploaded_by bigint NOT NULL REFERENCES users(id),
    filename text NOT NULL,
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
    content bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS task_comments_task ON task_comments (task_id, id);
CREATE INDEX IF NOT EXISTS task_attachments_task ON task_attachments (task_id, id);

CREATE TABLE IF NOT EXISTS task_creation_requests (
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    request_key text NOT NULL,
    payload_hash text NOT NULL,
    task_id bigint NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, project_id, request_key)
);

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS is_admin boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS can_create boolean NOT NULL DEFAULT false;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS owner_id bigint REFERENCES users(id);

-- Carry over contributors once. Subsequent startups must respect membership removals.
DO $$
BEGIN
    IF to_regclass('project_members') IS NULL THEN
        CREATE TABLE project_members (
            project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            PRIMARY KEY (project_id, user_id)
        );
        INSERT INTO project_members
        SELECT project_id, assignee_id FROM tasks WHERE assignee_id IS NOT NULL
        UNION SELECT t.project_id, c.author_id FROM tasks t JOIN task_comments c ON c.task_id = t.id
        UNION SELECT t.project_id, a.uploaded_by FROM tasks t JOIN task_attachments a ON a.task_id = t.id;
    END IF;
END $$;

ALTER TABLE projects ADD COLUMN IF NOT EXISTS public_intake boolean NOT NULL DEFAULT false;
ALTER TABLE project_members ADD COLUMN IF NOT EXISTS role text NOT NULL DEFAULT 'developer'
    CHECK (role IN ('admin', 'developer'));

CREATE TABLE IF NOT EXISTS task_relations (
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    first_id bigint NOT NULL,
    second_id bigint NOT NULL,
    PRIMARY KEY (project_id, first_id, second_id),
    CHECK (first_id < second_id),
    FOREIGN KEY (project_id, first_id) REFERENCES tasks(project_id, id) ON DELETE CASCADE,
    FOREIGN KEY (project_id, second_id) REFERENCES tasks(project_id, id) ON DELETE CASCADE
);

ALTER TABLE tasks
    ADD COLUMN IF NOT EXISTS manual_progress smallint NOT NULL DEFAULT 0 CHECK (manual_progress BETWEEN 0 AND 100 AND manual_progress % 10 = 0),
    ADD COLUMN IF NOT EXISTS sort_position bigint;
UPDATE tasks SET sort_position=id WHERE sort_position IS NULL;
ALTER TABLE tasks ALTER COLUMN sort_position SET NOT NULL;

ALTER TABLE tasks
    ADD COLUMN IF NOT EXISTS task_kind text NOT NULL DEFAULT 'task'
        CHECK (task_kind IN ('task','group') AND (task_kind='task' OR
            (planned_start IS NULL AND due_date IS NULL AND assignee_id IS NULL
             AND manual_progress=0 AND priority='normal' AND status='todo' AND started_at IS NULL AND ended_at IS NULL))),
    ADD COLUMN IF NOT EXISTS kind_version bigint NOT NULL DEFAULT 1;

-- Reject conversions based on a stale view of the schedule or execution state.
CREATE OR REPLACE FUNCTION taskline_kind_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD IS DISTINCT FROM NEW THEN
        NEW.kind_version := OLD.kind_version + 1;
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER task_kind_version BEFORE UPDATE ON tasks
FOR EACH ROW EXECUTE FUNCTION taskline_kind_version();

CREATE TABLE IF NOT EXISTS project_tags (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name text NOT NULL, UNIQUE(project_id,name), UNIQUE(project_id,id)
);
CREATE TABLE IF NOT EXISTS task_tags (
    project_id bigint NOT NULL,
    task_id bigint NOT NULL,
    tag_id bigint NOT NULL,
    PRIMARY KEY(task_id,tag_id),
    FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,tag_id) REFERENCES project_tags(project_id,id) ON DELETE CASCADE
);
-- Workspace-wide labels that group projects. project_tags above are the task tags inside one project.
CREATE TABLE IF NOT EXISTS project_labels (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL
);
-- Independent private projects may use the same name without sharing spelling or identity.
-- Retain existing IDs and links when upgrading from the globally unique index.
DROP INDEX IF EXISTS project_labels_name;
CREATE INDEX IF NOT EXISTS project_labels_lookup ON project_labels (lower(name));
CREATE TABLE IF NOT EXISTS project_label_links (
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    label_id bigint NOT NULL REFERENCES project_labels(id) ON DELETE CASCADE,
    PRIMARY KEY(project_id,label_id)
);
CREATE INDEX IF NOT EXISTS project_label_links_label ON project_label_links (label_id);
-- Older project deletions cascaded to links only.
DELETE FROM project_labels l WHERE NOT EXISTS (SELECT FROM project_label_links x WHERE x.label_id=l.id);
CREATE TABLE IF NOT EXISTS project_visits (
    user_id bigint REFERENCES users(id) ON DELETE CASCADE,
    project_id bigint REFERENCES projects(id) ON DELETE CASCADE,
    visited_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(user_id,project_id)
);
CREATE TABLE IF NOT EXISTS availability (
    user_id bigint REFERENCES users(id) ON DELETE CASCADE,
    day date NOT NULL, capacity smallint NOT NULL CHECK(capacity BETWEEN 0 AND 100),
    PRIMARY KEY(user_id,day)
);
CREATE TABLE IF NOT EXISTS task_history (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    task_id bigint NOT NULL, actor_id bigint REFERENCES users(id),
    action text NOT NULL, detail jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS task_history_project_time ON task_history(project_id,created_at);
CREATE INDEX IF NOT EXISTS task_history_task ON task_history(task_id,id);
CREATE UNIQUE INDEX IF NOT EXISTS task_history_legacy ON task_history(task_id) WHERE action='legacy_complete';
INSERT INTO task_history(project_id,task_id,action,detail,created_at)
SELECT project_id,id,'legacy_complete',jsonb_build_object('title',title),ended_at FROM tasks t
WHERE status='done' AND ended_at IS NOT NULL AND NOT EXISTS
(SELECT 1 FROM task_history h WHERE h.task_id=t.id AND h.action='status' AND h.detail->>'to'='done')
ON CONFLICT DO NOTHING;
ALTER TABLE task_history ADD COLUMN IF NOT EXISTS transaction_id bigint NOT NULL DEFAULT txid_current();

CREATE OR REPLACE FUNCTION taskline_history(pid bigint, tid bigint, kind text, changes jsonb)
RETURNS void LANGUAGE sql AS $$
    -- Deleting a project cascades to its tasks; their history rows must not reference the vanished project.
    INSERT INTO task_history(project_id,task_id,actor_id,action,detail)
    SELECT pid,tid,nullif(current_setting('taskline.actor',true),'')::bigint,kind,changes
    WHERE EXISTS (SELECT 1 FROM projects WHERE id=pid);
$$;

CREATE OR REPLACE FUNCTION taskline_audit_task() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE entry record;
BEGIN
    IF TG_OP='INSERT' THEN
        PERFORM taskline_history(NEW.project_id,NEW.id,'create',to_jsonb(NEW));
    ELSIF TG_OP='DELETE' THEN
        PERFORM taskline_history(OLD.project_id,OLD.id,'delete',to_jsonb(OLD));
    ELSE
        FOR entry IN SELECT * FROM (VALUES
            ('task_kind','task_kind'),('status', 'status'),('assignee_id','assignee'),('manual_progress','progress'),
            ('sort_position','reorder'),('parent_id','parent'),('planned_start','schedule'),
            ('due_date','schedule'),('title','title'),('description','description'),
            ('started_at','actual_start'),('ended_at','actual_end')) AS fields(col,kind) LOOP
            IF to_jsonb(OLD)->entry.col IS DISTINCT FROM to_jsonb(NEW)->entry.col THEN
                PERFORM taskline_history(NEW.project_id,NEW.id,entry.kind,jsonb_build_object(
                    'field',entry.col,'from',to_jsonb(OLD)->entry.col,'to',to_jsonb(NEW)->entry.col,'title',NEW.title));
            END IF;
        END LOOP;
    END IF;
    RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER audit_tasks AFTER INSERT OR UPDATE OR DELETE ON tasks
FOR EACH ROW EXECUTE FUNCTION taskline_audit_task();

CREATE OR REPLACE FUNCTION taskline_audit_aux() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r record; pid bigint;
BEGIN
    IF TG_OP='DELETE' THEN r=OLD; ELSE r=NEW; END IF;
    IF TG_TABLE_NAME='task_tags' THEN
        PERFORM taskline_history(r.project_id,r.task_id,'tag',jsonb_build_object('operation',TG_OP,'tag_id',r.tag_id));
    ELSIF TG_TABLE_NAME='task_relations' THEN
        PERFORM taskline_history(r.project_id,r.first_id,'relation',jsonb_build_object('operation',TG_OP,'related_id',r.second_id));
        PERFORM taskline_history(r.project_id,r.second_id,'relation',jsonb_build_object('operation',TG_OP,'related_id',r.first_id));
    ELSE
        SELECT project_id INTO pid FROM tasks WHERE id=r.task_id;
        PERFORM taskline_history(pid,r.task_id,TG_ARGV[0],CASE WHEN TG_OP='UPDATE' AND TG_TABLE_NAME='task_comments' THEN
            jsonb_build_object('id',r.id,'from',to_jsonb(OLD)->>'body','to',to_jsonb(NEW)->>'body')
            WHEN TG_OP='UPDATE' THEN jsonb_build_object('id',r.id,'from',to_jsonb(OLD)->>'filename','to',to_jsonb(NEW)->>'filename')
            ELSE jsonb_build_object('id',r.id) END);
    END IF;
    RETURN NULL;
END $$;
CREATE OR REPLACE TRIGGER audit_tags AFTER INSERT OR DELETE ON task_tags FOR EACH ROW EXECUTE FUNCTION taskline_audit_aux();
CREATE OR REPLACE TRIGGER audit_links AFTER INSERT OR DELETE ON task_relations FOR EACH ROW EXECUTE FUNCTION taskline_audit_aux();
CREATE OR REPLACE TRIGGER audit_comments AFTER INSERT OR UPDATE ON task_comments FOR EACH ROW EXECUTE FUNCTION taskline_audit_aux('comment');
CREATE OR REPLACE TRIGGER audit_attachments AFTER INSERT OR UPDATE ON task_attachments FOR EACH ROW EXECUTE FUNCTION taskline_audit_aux('attachment');
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS group_hue smallint NOT NULL DEFAULT floor(random()*360)::smallint;

ALTER TABLE projects ADD COLUMN IF NOT EXISTS documents_enabled boolean NOT NULL DEFAULT false;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS document_ai_enabled boolean;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS wiki_enabled boolean;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS document_mcp_enabled boolean NOT NULL DEFAULT false;
CREATE TABLE IF NOT EXISTS service_settings (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    document_mcp_enabled boolean NOT NULL DEFAULT false
);
INSERT INTO service_settings (singleton) VALUES (true) ON CONFLICT DO NOTHING;
ALTER TABLE projects ADD COLUMN IF NOT EXISTS roster_enabled boolean NOT NULL DEFAULT false;

ALTER TABLE users ADD COLUMN IF NOT EXISTS roster_managed boolean;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema=current_schema()
               AND table_name='project_members' AND column_name='roster_managed') THEN
        UPDATE users u SET roster_managed=legacy.managed
        FROM (SELECT user_id, bool_or(roster_managed) AS managed FROM project_members GROUP BY user_id) legacy
        WHERE u.id=legacy.user_id AND u.roster_managed IS NULL;
    END IF;
END $$;
UPDATE users SET roster_managed=true WHERE roster_managed IS NULL;
ALTER TABLE users ALTER COLUMN roster_managed SET DEFAULT true, ALTER COLUMN roster_managed SET NOT NULL;

-- Ordinary parent deadlines are derived from all descendant leaves, including closed tasks.
-- Classification groups pass dates through without storing a deadline.
CREATE OR REPLACE FUNCTION taskline_refresh_due_dates(target_project bigint DEFAULT NULL)
RETURNS void LANGUAGE sql AS $$
    WITH RECURSIVE descendants(project_id, id, parent_id, due_date) AS (
        SELECT t.project_id, t.id, t.parent_id, t.due_date
        FROM tasks t
        WHERE (target_project IS NULL OR t.project_id=target_project)
          AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.project_id=t.project_id AND c.parent_id=t.id)
        UNION ALL
        SELECT p.project_id, p.id, p.parent_id, d.due_date
        FROM descendants d JOIN tasks p ON p.project_id=d.project_id AND p.id=d.parent_id
    ), deadlines AS (
        SELECT d.project_id, d.id, max(d.due_date) AS due_date
        FROM descendants d
        WHERE EXISTS (SELECT 1 FROM tasks c WHERE c.project_id=d.project_id AND c.parent_id=d.id)
        GROUP BY d.project_id, d.id
    )
    UPDATE tasks t SET due_date=d.due_date
    FROM deadlines d WHERE t.project_id=d.project_id AND t.id=d.id AND t.task_kind='task'
      AND t.due_date IS DISTINCT FROM d.due_date;
$$;
SELECT taskline_refresh_due_dates();

-- Immutable file revisions and project-scoped task associations.
CREATE TABLE IF NOT EXISTS project_documents (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    title text NOT NULL, description text NOT NULL DEFAULT '',
    current_version_id bigint,
    created_by bigint NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    archived_at timestamptz,
    UNIQUE(project_id,id)
);
CREATE TABLE IF NOT EXISTS document_versions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    revision integer NOT NULL CHECK (revision > 0),
    storage_key text NOT NULL UNIQUE,
    filename text NOT NULL, content_type text NOT NULL,
    size_bytes bigint NOT NULL CHECK(size_bytes > 0), sha256 text NOT NULL,
    created_by bigint NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(document_id,id), UNIQUE(document_id,revision)
);
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='project_documents'::regclass AND conname='document_current_version_fk') THEN
        ALTER TABLE project_documents ADD CONSTRAINT document_current_version_fk
            FOREIGN KEY(id,current_version_id) REFERENCES document_versions(document_id,id);
    END IF;
END $$;
CREATE INDEX IF NOT EXISTS project_documents_project ON project_documents(project_id,id DESC) WHERE archived_at IS NULL;
CREATE TABLE IF NOT EXISTS document_task_links (
    project_id bigint NOT NULL, document_id bigint NOT NULL, task_id bigint NOT NULL,
    created_by bigint NOT NULL REFERENCES users(id), created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(document_id,task_id),
    FOREIGN KEY(project_id,document_id) REFERENCES project_documents(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,task_id) REFERENCES tasks(project_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS document_task_links_task ON document_task_links(project_id,task_id);
CREATE TABLE IF NOT EXISTS document_upload_intents (
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id bigint NOT NULL REFERENCES users(id), request_key text NOT NULL,
    fingerprint text NOT NULL, state text NOT NULL CHECK(state IN ('pending','failed','complete')),
    claim_token text, lease_until timestamptz, storage_key text NOT NULL,
    document_id bigint REFERENCES project_documents(id), version_id bigint REFERENCES document_versions(id),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id,user_id,request_key)
);

CREATE INDEX IF NOT EXISTS document_upload_intents_version ON document_upload_intents(version_id)
    WHERE version_id IS NOT NULL;

-- Source references for authorization-aware assistant conversation history.
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS sources jsonb NOT NULL DEFAULT '[]'::jsonb;

-- Reviewed, project-wide summaries. Generated suggestions never overwrite edited text.
CREATE TABLE IF NOT EXISTS project_wiki (
    project_id bigint PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    title text NOT NULL DEFAULT 'Project overview',
    body text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published')),
    citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    suggestion text,
    suggestion_citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS project_wiki_jobs (
    project_id bigint PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
    generation bigint NOT NULL DEFAULT 1,
    status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued','running','done','failed')),
    locked_at timestamptz,
    error text,
    updated_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE project_wiki ADD COLUMN IF NOT EXISTS published_title text,
    ADD COLUMN IF NOT EXISTS published_body text,
    ADD COLUMN IF NOT EXISTS published_citations jsonb NOT NULL DEFAULT '[]'::jsonb,
    ADD COLUMN IF NOT EXISTS published_at timestamptz,
    ADD COLUMN IF NOT EXISTS edit_version bigint NOT NULL DEFAULT 0;
ALTER TABLE project_wiki_jobs ADD COLUMN IF NOT EXISTS claim_token text;
ALTER TABLE project_wiki_jobs ADD COLUMN IF NOT EXISTS attempt integer NOT NULL DEFAULT 0;
ALTER TABLE project_wiki_jobs ADD COLUMN IF NOT EXISTS overview_language text NOT NULL DEFAULT 'en';
ALTER TABLE project_wiki ADD COLUMN IF NOT EXISTS suggestion_version bigint NOT NULL DEFAULT 0;
ALTER TABLE project_wiki ADD COLUMN IF NOT EXISTS published_revision bigint NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS wiki_revisions (
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    revision bigint NOT NULL CHECK (revision > 0),
    title text NOT NULL,
    body text NOT NULL,
    citations jsonb NOT NULL,
    published_by bigint REFERENCES users(id) ON DELETE SET NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(project_id, revision)
);
-- NULL means that an older publication predates dependency tracking and must
-- not be treated as source-free. New manual pages explicitly record [].
ALTER TABLE project_wiki ADD COLUMN IF NOT EXISTS draft_dependencies jsonb,
    ADD COLUMN IF NOT EXISTS suggestion_dependencies jsonb,
    ADD COLUMN IF NOT EXISTS published_dependencies jsonb;
ALTER TABLE wiki_revisions ADD COLUMN IF NOT EXISTS dependencies jsonb;
-- Preserve the current publication for deployments upgrading from the first wiki release.
INSERT INTO wiki_revisions(project_id,revision,title,body,citations,published_at)
    SELECT project_id,published_revision,published_title,published_body,published_citations,published_at
    FROM project_wiki WHERE status='published' AND published_revision > 0
        AND published_title IS NOT NULL AND published_body IS NOT NULL AND published_at IS NOT NULL
    ON CONFLICT(project_id,revision) DO NOTHING;
CREATE TABLE IF NOT EXISTS document_jobs (
  version_id bigint PRIMARY KEY REFERENCES document_versions(id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','ready','failed')),
  attempt integer NOT NULL DEFAULT 0,
  claim_token text,
  lease_until timestamptz,
  error text,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS document_jobs_claimable ON document_jobs(status, lease_until);
ALTER TABLE document_jobs ADD COLUMN IF NOT EXISTS overview_language text NOT NULL DEFAULT 'en';
CREATE TABLE IF NOT EXISTS document_passages (
  version_id bigint NOT NULL REFERENCES document_versions(id) ON DELETE CASCADE,
  ordinal integer NOT NULL CHECK (ordinal >= 0),
  page integer CHECK (page > 0),
  content text NOT NULL,
  PRIMARY KEY (version_id, ordinal)
);
-- Embedding work left after text extraction. It stays until it succeeds, so an unavailable provider loses nothing.
CREATE TABLE IF NOT EXISTS document_semantic_jobs (
  version_id bigint PRIMARY KEY REFERENCES document_versions(id) ON DELETE CASCADE,
  status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','processing','done')),
  attempts integer NOT NULL DEFAULT 0,
  claim_token text,
  -- When to try next; while processing, when another worker may take over.
  available_at timestamptz NOT NULL DEFAULT now(),
  error text,
  updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS document_semantic_jobs_open ON document_semantic_jobs(available_at) WHERE status<>'done';
CREATE INDEX IF NOT EXISTS document_passages_search ON document_passages USING gin (to_tsvector('simple', content));

-- External PostgreSQL services may not allow installing optional extensions.
DO $$
DECLARE
    trgm_schema name;
BEGIN
    BEGIN
        CREATE EXTENSION IF NOT EXISTS pg_trgm;
    EXCEPTION WHEN OTHERS THEN
        RAISE NOTICE 'Skipping optional pg_trgm extension: %', SQLERRM;
        RETURN;
    END;
    SELECT n.nspname INTO trgm_schema FROM pg_extension e
        JOIN pg_namespace n ON n.oid=e.extnamespace WHERE e.extname='pg_trgm';
    IF has_schema_privilege(trgm_schema, 'USAGE') THEN
        EXECUTE format('CREATE INDEX IF NOT EXISTS document_passages_content_trgm
            ON document_passages USING gin (lower(content) %I.gin_trgm_ops)', trgm_schema);
    END IF;
END $$;

-- Objects are deleted asynchronously after their metadata transaction commits.
CREATE TABLE IF NOT EXISTS document_object_cleanup (
    storage_key text PRIMARY KEY,
    available_at timestamptz NOT NULL DEFAULT now(),
    claim_token text, lease_until timestamptz,
    attempts integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);

-- A sharing decision is scoped to exactly one reviewed file version.
ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS shared_version_id bigint;
ALTER TABLE document_versions ADD COLUMN IF NOT EXISTS recommend_after timestamptz;
ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS access_level text NOT NULL DEFAULT 'developer'
    CHECK (access_level IN ('everyone','developer','admin'));
ALTER TABLE project_documents ADD COLUMN IF NOT EXISTS recommended_access_level text
    CHECK (recommended_access_level IN ('everyone','developer','admin'));
CREATE INDEX IF NOT EXISTS project_documents_pending_recommendation
    ON project_documents(current_version_id)
    WHERE recommended_access_level IS NULL AND archived_at IS NULL;

-- Deleting a project or expiring an intent must not orphan private objects.
CREATE OR REPLACE FUNCTION taskline_queue_document_objects() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME='project_documents' THEN
        INSERT INTO document_object_cleanup(storage_key)
            SELECT storage_key FROM document_versions WHERE document_id=OLD.id
            ON CONFLICT(storage_key) DO NOTHING;
    ELSIF OLD.state <> 'complete' THEN
        INSERT INTO document_object_cleanup(storage_key,available_at)
            VALUES(OLD.storage_key,now()+interval '1 hour') ON CONFLICT(storage_key) DO NOTHING;
    END IF;
    RETURN OLD;
END $$;
CREATE OR REPLACE TRIGGER queue_document_objects BEFORE DELETE ON project_documents
    FOR EACH ROW EXECUTE FUNCTION taskline_queue_document_objects();
CREATE OR REPLACE TRIGGER queue_document_intent_object BEFORE DELETE ON document_upload_intents
    FOR EACH ROW EXECUTE FUNCTION taskline_queue_document_objects();

-- Preserve stateless history for installations and accounts that never used document evidence.
ALTER TABLE users ADD COLUMN IF NOT EXISTS used_document_evidence boolean NOT NULL DEFAULT false;

-- User-authored wiki pages are independent of the generated project overview.
CREATE TABLE IF NOT EXISTS wiki_pages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    author_id bigint REFERENCES users(id) ON DELETE SET NULL,
    draft_title text NOT NULL,
    draft_body text NOT NULL,
    edit_version bigint NOT NULL DEFAULT 1,
    published_revision bigint NOT NULL DEFAULT 0,
    published_title text,
    published_body text,
    published_visibility text CHECK (published_visibility IN ('everyone','members','admin')),
    published_at timestamptz,
    archived_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(project_id,id)
);
CREATE INDEX IF NOT EXISTS wiki_pages_project ON wiki_pages(project_id,id DESC);
CREATE TABLE IF NOT EXISTS wiki_page_revisions (
    page_id bigint NOT NULL REFERENCES wiki_pages(id) ON DELETE CASCADE,
    revision bigint NOT NULL CHECK (revision > 0),
    title text NOT NULL, body text NOT NULL,
    visibility text NOT NULL CHECK (visibility IN ('everyone','members','admin')),
    published_by bigint REFERENCES users(id) ON DELETE SET NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(page_id,revision)
);

-- Inline wiki images use immutable private objects or a specific document revision.
CREATE TABLE IF NOT EXISTS wiki_images (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    storage_key text UNIQUE,
    source_document_id bigint, source_version_id bigint,
    media_type text NOT NULL, size_bytes bigint NOT NULL CHECK(size_bytes > 0), sha256 text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((storage_key IS NOT NULL AND source_document_id IS NULL AND source_version_id IS NULL)
        OR (storage_key IS NULL AND source_document_id IS NOT NULL AND source_version_id IS NOT NULL)),
    UNIQUE(project_id,id),
    FOREIGN KEY(project_id,source_document_id) REFERENCES project_documents(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(source_document_id,source_version_id) REFERENCES document_versions(document_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS wiki_image_links (
    project_id bigint NOT NULL, page_id bigint NOT NULL, image_id bigint NOT NULL,
    revision bigint,
    FOREIGN KEY(project_id,page_id) REFERENCES wiki_pages(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(project_id,image_id) REFERENCES wiki_images(project_id,id) ON DELETE CASCADE,
    FOREIGN KEY(page_id,revision) REFERENCES wiki_page_revisions(page_id,revision) ON DELETE CASCADE,
    UNIQUE NULLS NOT DISTINCT(page_id,revision,image_id)
);
CREATE INDEX IF NOT EXISTS wiki_image_links_image ON wiki_image_links(project_id,image_id);
ALTER TABLE wiki_images ADD COLUMN IF NOT EXISTS bound_page_id bigint;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='wiki_images'::regclass AND conname='wiki_image_bound_page_fk') THEN
        ALTER TABLE wiki_images ADD CONSTRAINT wiki_image_bound_page_fk
            FOREIGN KEY(project_id,bound_page_id) REFERENCES wiki_pages(project_id,id) ON DELETE CASCADE;
    END IF;
END $$;
CREATE TABLE IF NOT EXISTS wiki_image_intents (
    id text PRIMARY KEY, project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    storage_key text NOT NULL UNIQUE, state text NOT NULL CHECK(state IN ('pending','complete','failed')),
    image_id bigint REFERENCES wiki_images(id) ON DELETE SET NULL,
    lease_until timestamptz, created_at timestamptz NOT NULL DEFAULT now(), updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE FUNCTION taskline_queue_wiki_image_object() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_TABLE_NAME='wiki_images' THEN
        IF OLD.storage_key IS NOT NULL THEN
            INSERT INTO document_object_cleanup(storage_key) VALUES(OLD.storage_key) ON CONFLICT(storage_key) DO NOTHING;
        END IF;
    ELSIF TG_TABLE_NAME='wiki_image_intents' THEN
        IF OLD.state <> 'complete' THEN
            INSERT INTO document_object_cleanup(storage_key,available_at) VALUES(OLD.storage_key,now()+interval '1 hour') ON CONFLICT(storage_key) DO NOTHING;
        END IF;
    END IF;
    RETURN OLD;
END $$;
CREATE OR REPLACE TRIGGER queue_wiki_image_object BEFORE DELETE ON wiki_images
    FOR EACH ROW EXECUTE FUNCTION taskline_queue_wiki_image_object();
CREATE OR REPLACE TRIGGER queue_wiki_intent_object BEFORE DELETE ON wiki_image_intents
    FOR EACH ROW EXECUTE FUNCTION taskline_queue_wiki_image_object();

-- Names and timestamps are captured with the relevant draft or publication;
-- later draft activity must not change a published byline.
ALTER TABLE wiki_pages ADD COLUMN IF NOT EXISTS author_name text,
    ADD COLUMN IF NOT EXISTS draft_editor_name text,
    ADD COLUMN IF NOT EXISTS draft_edited_at timestamptz,
    ADD COLUMN IF NOT EXISTS published_editor_name text,
    ADD COLUMN IF NOT EXISTS published_edited_at timestamptz,
    ADD COLUMN IF NOT EXISTS published_publisher_name text;
ALTER TABLE wiki_page_revisions ADD COLUMN IF NOT EXISTS editor_name text,
    ADD COLUMN IF NOT EXISTS edited_at timestamptz,
    ADD COLUMN IF NOT EXISTS publisher_name text;
UPDATE wiki_pages w SET author_name=u.name FROM users u WHERE w.author_name IS NULL AND w.author_id=u.id;
UPDATE wiki_page_revisions r SET publisher_name=u.name FROM users u
    WHERE r.publisher_name IS NULL AND r.published_by=u.id;
UPDATE wiki_pages w SET published_publisher_name=r.publisher_name FROM wiki_page_revisions r
    WHERE w.published_publisher_name IS NULL AND r.page_id=w.id AND r.revision=w.published_revision;

-- Existing true values were historically the default even when documents were
-- disabled server-wide. Migrate once: retain enabled projects with stored
-- document/wiki work, keep explicit false values, and turn empty projects off.
-- New projects are opt-in. Subsequent starts never revisit the user's choice.
ALTER TABLE projects ALTER COLUMN documents_enabled SET DEFAULT false;
CREATE TABLE IF NOT EXISTS taskline_schema_migrations (
    name text PRIMARY KEY,
    applied_at timestamptz NOT NULL DEFAULT now()
);
DO $$
BEGIN
    INSERT INTO taskline_schema_migrations(name) VALUES('documents_project_opt_in_v1') ON CONFLICT DO NOTHING;
    IF FOUND THEN
        UPDATE projects p SET documents_enabled=false
        WHERE p.documents_enabled
          AND NOT EXISTS (SELECT 1 FROM project_documents d WHERE d.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM project_wiki w WHERE w.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM project_wiki_jobs j WHERE j.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM wiki_revisions r WHERE r.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM wiki_pages w WHERE w.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM wiki_images i WHERE i.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM wiki_image_intents i WHERE i.project_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM document_upload_intents i WHERE i.project_id=p.id);
    END IF;
END $$;

-- Role model: integrated viewers, project viewers and requesters.
-- Owner-level access keeps the stored value 'admin' and is presented as "owner".
ALTER TABLE users ADD COLUMN IF NOT EXISTS is_viewer boolean NOT NULL DEFAULT false;
DO $$ BEGIN
    ALTER TABLE project_members DROP CONSTRAINT IF EXISTS project_members_role_check;
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conrelid='project_members'::regclass AND conname='project_members_role_v2') THEN
        ALTER TABLE project_members ADD CONSTRAINT project_members_role_v2
            CHECK (role IN ('admin','developer','viewer','requester'));
    END IF;
END $$;

-- Requesters see only the tasks they created (and everything beneath them).
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS created_by bigint REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX IF NOT EXISTS tasks_created_by ON tasks(project_id,created_by);
CREATE OR REPLACE FUNCTION taskline_default_task_creator() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.created_by IS NULL THEN
        NEW.created_by := nullif(current_setting('taskline.actor',true),'')::bigint;
    END IF;
    RETURN NEW;
END $$;
CREATE OR REPLACE TRIGGER default_task_creator BEFORE INSERT ON tasks
    FOR EACH ROW EXECUTE FUNCTION taskline_default_task_creator();
DO $$
BEGIN
    INSERT INTO taskline_schema_migrations(name) VALUES('tasks_created_by_backfill_v1') ON CONFLICT DO NOTHING;
    IF FOUND THEN
        UPDATE tasks t SET created_by=h.actor_id
        FROM (SELECT DISTINCT ON (task_id) task_id,actor_id FROM task_history
              WHERE action='create' AND actor_id IS NOT NULL ORDER BY task_id,id) h
        WHERE h.task_id=t.id AND t.created_by IS NULL;
    END IF;
END $$;

CREATE OR REPLACE FUNCTION taskline_requester_can_see(pid bigint, tid bigint, uid bigint) RETURNS boolean
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE chain(id,parent_id,created_by) AS (
        SELECT id,parent_id,created_by FROM tasks WHERE project_id=pid AND id=tid
        UNION ALL
        SELECT t.id,t.parent_id,t.created_by FROM tasks t JOIN chain c ON t.id=c.parent_id AND t.project_id=pid
    ) SELECT coalesce(bool_or(created_by=uid),false) FROM chain
$$;

-- Roles determined by the project's own settings, membership, and system permissions.
CREATE OR REPLACE FUNCTION taskline_direct_project_role(pid bigint, uid bigint) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT CASE
        WHEN us.is_admin THEN 'admin'
        -- An owner removed from the member list keeps no access unless the project is otherwise open to them.
        WHEN pr.owner_id=uid AND (m.role IS NOT NULL OR pr.public_intake OR us.is_viewer) THEN 'admin'
        WHEN m.role IS NOT NULL THEN CASE WHEN m.role='requester' AND us.is_viewer THEN 'viewer' ELSE m.role END
        WHEN us.is_viewer THEN 'viewer'
        WHEN pr.public_intake THEN 'requester'
    END
    FROM projects pr JOIN users us ON us.id=uid
    LEFT JOIN project_members m ON m.project_id=pr.id AND m.user_id=uid
    WHERE pr.id=pid
$$;

-- Reserve each approved change before dispatch, even when its response is lost.
CREATE TABLE IF NOT EXISTS agent_approvals (
    entry_id bigint NOT NULL REFERENCES agent_history(id) ON DELETE CASCADE,
    proposal_index integer NOT NULL CHECK (proposal_index >= 0),
    status text NOT NULL CHECK (status IN ('pending', 'done')),
    PRIMARY KEY (entry_id, proposal_index)
);

-- Server-owned assistant turns: idempotent request keys, processing status, and restorable proposals.
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS request_key text;
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS status text NOT NULL DEFAULT 'done';
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS payload jsonb NOT NULL DEFAULT '{}'::jsonb;
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS applied jsonb NOT NULL DEFAULT '[]'::jsonb;
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname='agent_history_status_check') THEN
        ALTER TABLE agent_history ADD CONSTRAINT agent_history_status_check CHECK (status IN ('pending','done','failed'));
    END IF;
END $$;
CREATE UNIQUE INDEX IF NOT EXISTS agent_history_request ON agent_history (user_id, request_key, role) WHERE request_key IS NOT NULL;
ALTER TABLE agent_history ADD COLUMN IF NOT EXISTS heartbeat_at timestamptz;

-- Set-based requester scope: every task created by the user plus all its descendants, found in one recursive pass.
CREATE OR REPLACE FUNCTION taskline_own_tasks(uid bigint) RETURNS TABLE(project_id bigint, id bigint)
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE own(project_id,id) AS (
        SELECT t.project_id,t.id FROM tasks t WHERE t.created_by=uid
        UNION
        SELECT c.project_id,c.id FROM tasks c JOIN own o ON c.parent_id=o.id AND c.project_id=o.project_id
    ) SELECT project_id,id FROM own
$$;

-- Account-permission and membership changes, kept for review.
CREATE TABLE IF NOT EXISTS audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    actor_id bigint REFERENCES users(id) ON DELETE SET NULL,
    action text NOT NULL,
    project_id bigint REFERENCES projects(id) ON DELETE SET NULL,
    target_user_id bigint REFERENCES users(id) ON DELETE SET NULL,
    detail jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS audit_log_created ON audit_log (created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS audit_log_project ON audit_log (project_id, created_at DESC);

-- Sign-in and registration attempts, used to slow password guessing.
CREATE TABLE IF NOT EXISTS auth_attempts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    kind text NOT NULL,
    identity text NOT NULL,
    success boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS auth_attempts_lookup ON auth_attempts (kind, identity, created_at);

-- Administrator-issued, single-use password reset links (no mail server required).
CREATE TABLE IF NOT EXISTS password_resets (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash text NOT NULL UNIQUE,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_at timestamptz
);

-- Archived projects are read-only for everyone until an owner or system administrator restores them.
ALTER TABLE projects ADD COLUMN IF NOT EXISTS archived_at timestamptz;

-- Owners and administrators of active ancestors administer active descendants.
CREATE OR REPLACE FUNCTION taskline_base_project_role(pid bigint, uid bigint) RETURNS text
LANGUAGE sql STABLE AS $$
    WITH RECURSIVE ancestors(id) AS (
        SELECT id FROM projects WHERE id=pid AND archived_at IS NULL
        UNION
        SELECT p.id FROM ancestors a
        JOIN project_relations r ON r.child_project_id=a.id
        JOIN projects p ON p.id=r.parent_project_id AND p.archived_at IS NULL
    )
    SELECT CASE
        WHEN direct.role='admin' THEN 'admin'
        WHEN EXISTS (
            SELECT 1 FROM ancestors a WHERE a.id<>pid AND taskline_direct_project_role(a.id,uid)='admin'
        ) THEN 'admin'
        ELSE direct.role
    END
    FROM (SELECT taskline_direct_project_role(pid,uid) AS role) direct
$$;

CREATE TABLE IF NOT EXISTS notifications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind text NOT NULL,
    project_id bigint REFERENCES projects(id) ON DELETE CASCADE,
    task_id bigint,
    actor_id bigint REFERENCES users(id) ON DELETE SET NULL,
    title text NOT NULL DEFAULT '',
    body text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    read_at timestamptz
);
CREATE INDEX IF NOT EXISTS notifications_inbox ON notifications (user_id, created_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS notifications_unread ON notifications (user_id) WHERE read_at IS NULL;
-- One reminder per task, kind and day, so a scheduler can run repeatedly.
ALTER TABLE notifications ADD COLUMN IF NOT EXISTS dedupe_key text;
CREATE UNIQUE INDEX IF NOT EXISTS notifications_dedupe ON notifications (user_id, dedupe_key) WHERE dedupe_key IS NOT NULL;

-- Archiving disables writes without widening a requester's read access.
CREATE OR REPLACE FUNCTION taskline_project_read_role(pid bigint, uid bigint) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN pr.archived_at IS NOT NULL AND r.role IN ('admin','developer') THEN 'viewer' ELSE r.role END
    FROM projects pr CROSS JOIN LATERAL (SELECT taskline_base_project_role(pr.id,uid) AS role) r
    WHERE pr.id=pid
$$;

CREATE OR REPLACE FUNCTION taskline_project_role(pid bigint, uid bigint) RETURNS text
LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN pr.archived_at IS NOT NULL AND r.role IS NOT NULL THEN 'viewer' ELSE r.role END
    FROM projects pr CROSS JOIN LATERAL (SELECT taskline_base_project_role(pr.id,uid) AS role) r
    WHERE pr.id=pid
$$;

-- Attachments may live in object storage (TASKLINE_ATTACHMENTS_EXTERNAL=true); legacy rows keep their bytes inline.
ALTER TABLE task_attachments ALTER COLUMN content DROP NOT NULL;
ALTER TABLE task_attachments ADD COLUMN IF NOT EXISTS storage_key text;
ALTER TABLE task_attachments ADD COLUMN IF NOT EXISTS head bytea;
DO $$ BEGIN
    ALTER TABLE task_attachments ADD CONSTRAINT task_attachments_body CHECK (content IS NOT NULL OR storage_key IS NOT NULL);
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
CREATE UNIQUE INDEX IF NOT EXISTS task_attachments_key ON task_attachments (storage_key) WHERE storage_key IS NOT NULL;
CREATE OR REPLACE FUNCTION taskline_queue_attachment_object() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.storage_key IS NOT NULL AND (TG_OP = 'DELETE' OR NEW.storage_key IS DISTINCT FROM OLD.storage_key) THEN
        INSERT INTO document_object_cleanup(storage_key) VALUES(OLD.storage_key) ON CONFLICT(storage_key) DO NOTHING;
    END IF;
    RETURN COALESCE(NEW, OLD);
END $$;
CREATE OR REPLACE TRIGGER queue_attachment_object AFTER DELETE OR UPDATE OF storage_key ON task_attachments
    FOR EACH ROW EXECUTE FUNCTION taskline_queue_attachment_object();

-- Task templates and recurring rules.
CREATE TABLE IF NOT EXISTS task_templates (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name text NOT NULL,
    items jsonb NOT NULL,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS task_templates_project ON task_templates (project_id, id);

CREATE TABLE IF NOT EXISTS recurring_rules (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id bigint NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name text NOT NULL,
    cron text NOT NULL,
    timezone text NOT NULL DEFAULT 'UTC',
    template_id bigint REFERENCES task_templates(id),
    title text,
    description text NOT NULL DEFAULT '',
    priority text NOT NULL DEFAULT 'normal' CHECK (priority IN ('high', 'normal', 'low')),
    due_offset_days integer CHECK (due_offset_days BETWEEN 0 AND 3650),
    skip_if_open boolean NOT NULL DEFAULT false,
    enabled boolean NOT NULL DEFAULT true,
    next_run_at timestamptz NOT NULL,
    last_run_at timestamptz,
    last_error text,
    created_by bigint REFERENCES users(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (template_id IS NOT NULL OR title IS NOT NULL)
);
-- Consecutive failed attempts of the current run; the scheduler retries before moving to the next period.
ALTER TABLE recurring_rules ADD COLUMN IF NOT EXISTS failures integer NOT NULL DEFAULT 0;
CREATE INDEX IF NOT EXISTS recurring_rules_due ON recurring_rules (next_run_at) WHERE enabled;
CREATE INDEX IF NOT EXISTS recurring_rules_project ON recurring_rules (project_id, id);
ALTER TABLE tasks ADD COLUMN IF NOT EXISTS recurring_rule_id bigint;
CREATE INDEX IF NOT EXISTS tasks_recurring_rule ON tasks (recurring_rule_id) WHERE recurring_rule_id IS NOT NULL;

-- Indexes on foreign keys used by joins, membership lookups and ON DELETE CASCADE.
CREATE INDEX IF NOT EXISTS sessions_user ON sessions (user_id);
CREATE INDEX IF NOT EXISTS projects_owner ON projects (owner_id);
CREATE INDEX IF NOT EXISTS project_members_user ON project_members (user_id);
CREATE INDEX IF NOT EXISTS tasks_assignee ON tasks (assignee_id) WHERE assignee_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS task_comments_author ON task_comments (author_id);
CREATE INDEX IF NOT EXISTS task_relations_second ON task_relations (project_id, second_id);
CREATE INDEX IF NOT EXISTS task_tags_task ON task_tags (project_id, task_id);
CREATE INDEX IF NOT EXISTS task_creation_requests_project ON task_creation_requests (project_id);
CREATE INDEX IF NOT EXISTS task_creation_requests_task ON task_creation_requests (task_id);
CREATE INDEX IF NOT EXISTS agent_history_project ON agent_history (project_id);
CREATE INDEX IF NOT EXISTS project_visits_project ON project_visits (project_id);
CREATE INDEX IF NOT EXISTS notifications_project ON notifications (project_id);
CREATE INDEX IF NOT EXISTS password_resets_user ON password_resets (user_id);
CREATE INDEX IF NOT EXISTS document_task_links_doc ON document_task_links (project_id, document_id);
CREATE INDEX IF NOT EXISTS document_upload_intents_user ON document_upload_intents (user_id);
CREATE INDEX IF NOT EXISTS document_upload_intents_document ON document_upload_intents (document_id);
CREATE INDEX IF NOT EXISTS wiki_image_links_page ON wiki_image_links (project_id, page_id);
CREATE INDEX IF NOT EXISTS wiki_image_intents_image ON wiki_image_intents (image_id);
CREATE INDEX IF NOT EXISTS wiki_image_intents_project ON wiki_image_intents (project_id);
CREATE INDEX IF NOT EXISTS wiki_images_source_document ON wiki_images (project_id, source_document_id);

-- Per-project change counter. The workspace poll compares it (inside an ETag) to answer 304 without rebuilding the task list.
CREATE TABLE IF NOT EXISTS project_revisions (project_id bigint PRIMARY KEY, rev bigint NOT NULL DEFAULT 1);

CREATE OR REPLACE FUNCTION taskline_bump_project(pid bigint) RETURNS void LANGUAGE sql AS $$
    INSERT INTO project_revisions(project_id,rev) VALUES(pid,1)
    ON CONFLICT (project_id) DO UPDATE SET rev=project_revisions.rev+1
$$;

CREATE OR REPLACE FUNCTION taskline_rev_by_project() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM taskline_bump_project(CASE WHEN TG_OP='DELETE' THEN (to_jsonb(OLD)->>'project_id')::bigint ELSE (to_jsonb(NEW)->>'project_id')::bigint END);
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION taskline_rev_by_task() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE pid bigint;
BEGIN
    SELECT project_id INTO pid FROM tasks WHERE id=CASE WHEN TG_OP='DELETE' THEN OLD.task_id ELSE NEW.task_id END;
    IF pid IS NOT NULL THEN PERFORM taskline_bump_project(pid); END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION taskline_rev_by_user() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM taskline_bump_project(project_id) FROM project_members WHERE user_id=NEW.id;
    RETURN NULL;
END $$;

DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['tasks','task_tags','task_relations','project_tags','project_members'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS taskline_rev ON %I', t);
        EXECUTE format('CREATE TRIGGER taskline_rev AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION taskline_rev_by_project()', t);
    END LOOP;
    FOREACH t IN ARRAY ARRAY['task_comments','task_attachments'] LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS taskline_rev ON %I', t);
        EXECUTE format('CREATE TRIGGER taskline_rev AFTER INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION taskline_rev_by_task()', t);
    END LOOP;
END $$;
DROP TRIGGER IF EXISTS taskline_rev ON users;
CREATE TRIGGER taskline_rev AFTER UPDATE OF name, roster_managed ON users FOR EACH ROW EXECUTE FUNCTION taskline_rev_by_user();

-- Optional external delivery of notifications (webhook / e-mail); see backend/external_notifications.py.
CREATE TABLE IF NOT EXISTS notification_channels (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('webhook','email')),
    target text,
    enabled boolean NOT NULL DEFAULT true,
    kinds text[] NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (user_id, kind)
);
CREATE TABLE IF NOT EXISTS notification_deliveries (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    notification_id bigint NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    channel_id bigint NOT NULL REFERENCES notification_channels(id) ON DELETE CASCADE,
    status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','sent','failed','skipped')),
    attempts integer NOT NULL DEFAULT 0,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (notification_id, channel_id)
);
CREATE INDEX IF NOT EXISTS notification_deliveries_due ON notification_deliveries (next_attempt_at, id) WHERE status='pending';
CREATE INDEX IF NOT EXISTS notification_deliveries_channel ON notification_deliveries (channel_id);

CREATE OR REPLACE FUNCTION taskline_queue_deliveries() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO notification_deliveries(notification_id, channel_id)
    SELECT NEW.id, c.id FROM notification_channels c
    WHERE c.user_id=NEW.user_id AND c.enabled AND (cardinality(c.kinds)=0 OR NEW.kind = ANY(c.kinds));
    RETURN NULL;
END $$;
DROP TRIGGER IF EXISTS taskline_queue_deliveries ON notifications;
CREATE TRIGGER taskline_queue_deliveries AFTER INSERT ON notifications FOR EACH ROW EXECUTE FUNCTION taskline_queue_deliveries();

-- Last successful run of each background loop, for the readiness check and the administrator status panel.
CREATE TABLE IF NOT EXISTS job_heartbeats (
    name text PRIMARY KEY,
    interval_seconds integer NOT NULL,
    last_success_at timestamptz,
    last_error text,
    last_error_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE job_heartbeats ADD COLUMN IF NOT EXISTS details jsonb;

-- Optional two-step verification (TOTP); see backend/totp.py.
CREATE TABLE IF NOT EXISTS user_totp (
    user_id bigint PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    secret_enc text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    last_step bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS user_recovery_codes (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash text NOT NULL,
    used_at timestamptz
);
CREATE INDEX IF NOT EXISTS user_recovery_codes_user ON user_recovery_codes (user_id);
CREATE TABLE IF NOT EXISTS mfa_challenges (
    token_hash text PRIMARY KEY,
    user_id bigint NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    attempts integer NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS mfa_challenges_user ON mfa_challenges (user_id);

-- Typed Markdown backlinks stay current even after direct edits, pruning and republishing.
-- Visibility and current-version checks belong to each query, never to the index.
CREATE OR REPLACE FUNCTION taskline_knowledge_refs(body text) RETURNS text[]
LANGUAGE sql IMMUTABLE STRICT PARALLEL SAFE AS $$
    SELECT ARRAY(
        SELECT DISTINCT token[1] FROM regexp_matches(
            body, '\[\[((?:document|task|wiki):[1-9][0-9]{0,18})\]\]', 'g'
        ) AS token
    )
$$;
CREATE INDEX IF NOT EXISTS tasks_knowledge_refs ON tasks USING gin (taskline_knowledge_refs(description));
CREATE INDEX IF NOT EXISTS documents_knowledge_refs ON project_documents USING gin (taskline_knowledge_refs(description));
CREATE INDEX IF NOT EXISTS passages_knowledge_refs ON document_passages USING gin (taskline_knowledge_refs(content));
CREATE INDEX IF NOT EXISTS wiki_knowledge_refs ON wiki_pages USING gin (taskline_knowledge_refs(published_body));

-- A fresh token fences each lease. The delivery key survives retries and restarts.
ALTER TABLE notification_deliveries ADD COLUMN IF NOT EXISTS claim_token uuid;
ALTER TABLE notification_deliveries ADD COLUMN IF NOT EXISTS delivery_key uuid;
ALTER TABLE notification_deliveries ADD COLUMN IF NOT EXISTS failed_at timestamptz;
