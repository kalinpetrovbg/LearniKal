-- Apply after web-auth.sql and content.sql. No content is seeded here.
ALTER TABLE web_learning_attempts ADD COLUMN IF NOT EXISTS revision_id bigint
    REFERENCES content_revision(id);
ALTER TABLE web_learning_attempts ALTER COLUMN question_id DROP NOT NULL;
ALTER TABLE web_learning_attempts DROP CONSTRAINT IF EXISTS attempt_open_question;
ALTER TABLE web_learning_attempts ADD CONSTRAINT attempt_open_question CHECK (
    num_nonnulls(question_id, revision_id) = 1 OR
    (question_id IS NULL AND revision_id IS NULL AND status IN ('complete','skipped'))
);
CREATE INDEX IF NOT EXISTS attempt_revision_history
    ON web_learning_attempts(user_id, revision_id) WHERE revision_id IS NOT NULL;

CREATE TABLE IF NOT EXISTS content_report (
    attempt_id uuid PRIMARY KEY REFERENCES web_learning_attempts(id) ON DELETE CASCADE,
    reason text NOT NULL CHECK (reason IN ('unclear','incorrect','difficulty','coding','language')),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Older approved revisions stay readable only for their pinned attempts.
CREATE OR REPLACE VIEW lesson_revision AS
SELECT r.id AS revision_id, r.question_id AS content_id, r.prompt AS text, r.revision,
       r.difficulty, t.id AS topic_id, s.id AS subtopic_id, t.name AS topic_name,
       s.name AS subtopic_name
FROM content_revision r
JOIN content_status cs ON cs.id=r.id AND cs.state='approved'
JOIN content_question q ON q.id=r.question_id
JOIN content_objective o ON o.id=q.objective_id
JOIN subtopics s ON s.id=o.subtopic_id AND s.is_active
JOIN topics t ON t.id=s.topic_id AND t.is_active
WHERE r.language='en' AND r.prompt !~ '[\u0400-\u04FF]';

CREATE OR REPLACE VIEW lesson_pool AS
SELECT r.* FROM lesson_revision r JOIN content_available a ON a.id=r.revision_id;

CREATE OR REPLACE VIEW lesson_history AS
SELECT w.user_id, r.content_id, r.topic_id, a.score, a.created_at, a.id
FROM web_learning_attempts w
JOIN answers a ON a.id=w.answer_id AND a.user_id=w.user_id
JOIN lesson_revision r ON r.revision_id=w.revision_id
WHERE w.status='complete';
