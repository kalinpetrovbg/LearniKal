-- Browser authentication is isolated from the existing trusted API key.
CREATE TABLE IF NOT EXISTS web_sessions (
    token_digest bytea PRIMARY KEY CHECK (octet_length(token_digest) = 32),
    user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    user_version timestamptz NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS web_sessions_expiry ON web_sessions (expires_at);
CREATE INDEX IF NOT EXISTS web_sessions_user ON web_sessions (user_id);

CREATE TABLE IF NOT EXISTS web_auth_limits (
    bucket text PRIMARY KEY,
    window_started timestamptz NOT NULL,
    attempts integer NOT NULL CHECK (attempts > 0)
);
CREATE INDEX IF NOT EXISTS web_auth_limits_window ON web_auth_limits (window_started);

-- Browser attempts retain only question IDs, status and numeric answer references.
CREATE TABLE IF NOT EXISTS web_learning_attempts (
    id uuid PRIMARY KEY,
    user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    question_id integer NOT NULL REFERENCES questions(id) ON DELETE CASCADE,
    question_digest bytea NOT NULL,
    status text NOT NULL CHECK (status IN ('pending','evaluating','complete','skipped')),
    lease uuid,
    lease_until timestamptz,
    answer_id integer REFERENCES answers(id) ON DELETE SET NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS web_learning_one_open
    ON web_learning_attempts(user_id) WHERE status IN ('pending','evaluating');
CREATE INDEX IF NOT EXISTS web_learning_user_history ON web_learning_attempts(user_id, updated_at);
CREATE TABLE IF NOT EXISTS web_evaluation_quota (
    day date NOT NULL,
    bucket text NOT NULL,
    calls integer NOT NULL CHECK (calls > 0),
    PRIMARY KEY(day,bucket)
);

-- Learning preferences and bounded tutor assistance, no message content.
CREATE TABLE IF NOT EXISTS web_learning_preferences (
    user_id integer PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    daily_goal integer NOT NULL DEFAULT 5 CHECK (daily_goal BETWEEN 1 AND 10)
);
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS mode text NOT NULL DEFAULT 'adaptive';
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS help_count integer NOT NULL DEFAULT 0;
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS tutor_calls integer NOT NULL DEFAULT 0;
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS tutor_lease uuid;
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS tutor_lease_until timestamptz;

-- Email ownership and short-lived single-use recovery tokens.
CREATE TABLE IF NOT EXISTS web_verified_emails (
    user_id integer PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    email text NOT NULL,
    verified_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS web_account_tokens (
    digest bytea PRIMARY KEY CHECK(octet_length(digest)=32),
    user_id integer NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    email text NOT NULL,
    user_version timestamptz NOT NULL,
    purpose text NOT NULL CHECK(purpose IN ('verify','reset')),
    expires_at timestamptz NOT NULL
);
CREATE INDEX IF NOT EXISTS web_account_tokens_expiry ON web_account_tokens(expires_at);
CREATE INDEX IF NOT EXISTS web_account_tokens_user ON web_account_tokens(user_id);
