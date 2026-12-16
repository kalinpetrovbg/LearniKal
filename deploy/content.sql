-- Immutable question revisions. The portal migration installs no draft content.
CREATE TABLE IF NOT EXISTS content_objective (
    id text PRIMARY KEY CHECK (btrim(id) <> ''),
    subtopic_id bigint NOT NULL REFERENCES subtopics(id),
    goal text NOT NULL CHECK (btrim(goal) <> '')
);

CREATE TABLE IF NOT EXISTS content_question (
    id text PRIMARY KEY CHECK (btrim(id) <> ''),
    objective_id text NOT NULL REFERENCES content_objective(id)
);

CREATE TABLE IF NOT EXISTS content_revision (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    question_id text NOT NULL REFERENCES content_question(id),
    language text NOT NULL CHECK (language IN ('en','bg')),
    revision integer NOT NULL CHECK (revision > 0),
    difficulty integer NOT NULL CHECK (difficulty BETWEEN 1 AND 5),
    task text NOT NULL CHECK (btrim(task) <> ''),
    technology text NOT NULL CHECK (btrim(technology) <> ''),
    prompt text NOT NULL CHECK (btrim(prompt) <> ''),
    reference text NOT NULL CHECK (btrim(reference) <> ''),
    alternative text NOT NULL CHECK (btrim(alternative) <> ''),
    mistake text NOT NULL CHECK (btrim(mistake) <> ''),
    rubric text NOT NULL CHECK (btrim(rubric) <> ''),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(question_id, language, revision)
);

CREATE TABLE IF NOT EXISTS content_decision (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id bigint NOT NULL REFERENCES content_revision(id),
    actor text NOT NULL CHECK (actor = lower(btrim(actor)) AND actor <> ''),
    reason text NOT NULL CHECK (btrim(reason) <> ''),
    action text NOT NULL CHECK (action IN ('validate','endorse','approve','reject','retire')),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE(revision_id, action)
);

CREATE OR REPLACE FUNCTION content_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Content records are append-only';
END;
$$;

DO $$
DECLARE
    tab text;
BEGIN
    FOREACH tab IN ARRAY ARRAY['content_objective','content_question','content_revision','content_decision']
    LOOP
        EXECUTE format('CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE ON %I
                        FOR EACH ROW EXECUTE FUNCTION content_immutable()', tab);
    END LOOP;
END;
$$;

CREATE OR REPLACE VIEW content_status AS
SELECT r.id,
       CASE d.action WHEN 'approve' THEN 'approved' WHEN 'reject' THEN 'rejected'
                     WHEN 'retire' THEN 'retired' WHEN 'validate' THEN 'validated'
                     WHEN 'endorse' THEN 'validated' ELSE 'draft' END AS state
FROM content_revision r
LEFT JOIN LATERAL (
    SELECT action FROM content_decision WHERE revision_id=r.id ORDER BY id DESC LIMIT 1
) d ON true;

CREATE OR REPLACE FUNCTION content_transition() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    previous text;
    first_reviewer text;
BEGIN
    -- Serialize decisions on the same revision before inspecting the audit log.
    PERFORM 1 FROM content_revision WHERE id=NEW.revision_id FOR UPDATE;
    SELECT state INTO previous FROM content_status WHERE id=NEW.revision_id;
    SELECT actor INTO first_reviewer FROM content_decision
        WHERE revision_id=NEW.revision_id AND action='endorse';
    IF (previous='draft' AND NEW.action='validate')
        OR (previous IN ('draft','validated') AND NEW.action='reject')
        OR (previous='validated' AND NEW.action='endorse')
        OR (previous='validated' AND NEW.action='approve' AND first_reviewer <> NEW.actor)
        OR (previous='approved' AND NEW.action='retire') THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'Invalid content review transition';
END;
$$;

CREATE OR REPLACE TRIGGER review_transition BEFORE INSERT ON content_decision
FOR EACH ROW EXECUTE FUNCTION content_transition();

-- Select the newest approved revision per language. Retiring it must never
-- resurrect an older revision. Drafts do not hide an existing approval.
CREATE OR REPLACE VIEW content_available AS
SELECT id, question_id, language, revision, difficulty, task, technology, prompt
FROM (
    SELECT DISTINCT ON (r.question_id, r.language)
        r.id, r.question_id, r.language, r.revision, r.difficulty, r.task,
        r.technology, r.prompt, s.state
    FROM content_revision r JOIN content_status s ON s.id=r.id
    WHERE s.state IN ('approved','retired')
    ORDER BY r.question_id, r.language, r.revision DESC
) latest WHERE state='approved';

-- Trusted offline review evidence. No model output or marking key is exposed
-- by the learner views. A failed calibration supersedes older successes.
CREATE TABLE IF NOT EXISTS content_calibration (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    policy text NOT NULL,
    reviewer_a text NOT NULL,
    reviewer_b text NOT NULL CHECK (lower(reviewer_a) <> lower(reviewer_b)),
    fixture_digest text NOT NULL CHECK (fixture_digest ~ '^[0-9a-f]{64}$'),
    positives integer NOT NULL CHECK (positives >= 20),
    negatives integer NOT NULL CHECK (negatives >= 20),
    accepted_positives integer NOT NULL CHECK (accepted_positives BETWEEN 0 AND positives),
    accepted_negatives integer NOT NULL CHECK (accepted_negatives BETWEEN 0 AND negatives),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS content_review_evidence (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    revision_id bigint NOT NULL REFERENCES content_revision(id),
    policy text NOT NULL,
    reviewer_a text NOT NULL,
    reviewer_b text NOT NULL CHECK (lower(reviewer_a) <> lower(reviewer_b)),
    verdict jsonb NOT NULL,
    calibration_id bigint REFERENCES content_calibration(id),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS content_review_evidence_revision
    ON content_review_evidence(revision_id, id DESC);
CREATE INDEX IF NOT EXISTS content_calibration_policy_models
    ON content_calibration(policy, reviewer_a, reviewer_b, id DESC);
CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE ON content_calibration
    FOR EACH ROW EXECUTE FUNCTION content_immutable();
CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE ON content_review_evidence
    FOR EACH ROW EXECUTE FUNCTION content_immutable();

CREATE TABLE IF NOT EXISTS content_generation_evidence (
    revision_id bigint PRIMARY KEY REFERENCES content_revision(id),
    writer_model text NOT NULL CHECK (btrim(writer_model) <> ''),
    initial_reviewer text NOT NULL CHECK (btrim(initial_reviewer) <> ''
                                       AND lower(initial_reviewer) <> lower(writer_model)),
    policy text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE OR REPLACE TRIGGER immutable BEFORE UPDATE OR DELETE ON content_generation_evidence
    FOR EACH ROW EXECUTE FUNCTION content_immutable();
