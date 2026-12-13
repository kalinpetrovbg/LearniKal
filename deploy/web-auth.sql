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
