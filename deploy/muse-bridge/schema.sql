CREATE TABLE IF NOT EXISTS tasks (
    id             TEXT PRIMARY KEY,
    created_at     TEXT NOT NULL,
    expires_at     TEXT NOT NULL,
    instruction    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'pending',
    attempts       INTEGER NOT NULL DEFAULT 0,
    reserved_until TEXT,
    result         TEXT,
    error          TEXT,
    finished_at    TEXT,
    announced      INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status, created_at);
