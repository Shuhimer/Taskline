CREATE TABLE IF NOT EXISTS users (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    email text UNIQUE NOT NULL,
    password_hash text NOT NULL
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

CREATE TABLE IF NOT EXISTS projects (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    description text NOT NULL DEFAULT ''
);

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
