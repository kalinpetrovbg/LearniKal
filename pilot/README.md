# Python pilot review

The JSON contains 150 English drafts for Python 3.11. Each ID identifies a
catalog subtopic, objective, level and slot. The five levels cover recognition,
prediction, diagnosis, comparison and defense. Learners answer in words only. Never require code or pseudocode.
For internal verification, run supplied examples in isolation with
the named standard library modules imported. Treat inline function definitions
as separate statements from the calls that follow.

Run from the repository root with Python 3.11 or later.

```sh
python pilot/check.py
python pilot/check.py --worksheet ../review-a.md
python pilot/check.py --worksheet ../review-b.md
python pilot/check.py --key ../private/key.json
```

The optional private file holds the bank revision and an items map keyed by
question ID. Each entry contains reference, alternative, mistake and rubric
strings. Keep keys, completed worksheets and reviewer details outside Git.
The checker validates structure, exact normalized repeats and coverage.
ASCII is a pilot formatting rule. Reviewers check language, meaning and quality.

1. Two people independently solve the same 50 tasks, one per objective
   and level. Keep the key hidden until both submit. The worksheet command
   refuses to overwrite an existing file.
2. Compare solutions to each other and to the key. Record disagreements,
   ambiguities, proposed fixes and the bank digest privately. Check every
   remaining draft against its objective, solution and scoring criteria.
3. Test code in isolation. Resolve all failures, repeat review after edits
   and record both reviewers' decisions against the exact revision.

The checker never imports, approves or serves content. A passing check cannot
substitute for independent review. Future publication requires private
server-side storage of solutions and an approved revision.

## PostgreSQL staging

Use a disposable PostgreSQL 16 or newer database with the existing schema,
Python topic and pilot subtopics. Apply `deploy/content.sql` separately.
The production migration installs the structure without importing the pilot. From a trusted process
with a psycopg tuple-row connection, run the following inside a transaction.

```python
import json
from pathlib import Path
from pilot.stage import stage

key = json.loads(Path("../private/key.json").read_text(encoding="utf-8"))
with conn.transaction():
    inserted = stage(conn, key)
```

Staging checks the bank digest, inserts revision 1 once and rejects conflicting
content. It never writes to the portal question table. Keep the staging
database private. The revision table contains solutions and scoring criteria.

Review events follow validate, endorse and approve. A draft or validated
revision can be rejected. Approved revisions can be retired. Each event needs
a reason. The database requires different actor IDs for endorsement and
approval. Only a trusted operator may write events. Actor IDs are supplied
by the caller and require authenticated mapping before a web rollout.

Filter `content_available` by exact language. It exposes the latest approved
version without solutions. Retiring it does not restore an older version.
A new draft leaves the last approval visible. The deployed portal uses the English-only
`lesson_pool` view for new attempts and pins the revision until completion.

## Offline candidate worker

Run from the repository root with the application dependencies installed.
Preview the target slots or check a private key locally with no network calls.

```sh
python -m pilot.worker --limit 5
python -m pilot.worker --audit-key ../private/key.json --offset 0 --limit 10
```

The Python 3.11 pilot has 50 objective and difficulty combinations. The
worker starts with level 2. Use offsets to cover the remaining slots.
In audit mode offsets refer to the 150 existing questions in file order.
An audit checks the pinned digest and does not change approvals or records.

**Live execution incurs provider charges.** Add `--execute` only with a
configured provider budget. The worker uses `LEARNIKAL_OPENAI_API_KEY` and
`LEARNIKAL_REVIEW_MODEL`. Generation also needs a different
`LEARNIKAL_DRAFT_MODEL` and an autocommit connection to a dedicated staging
database via `LEARNIKAL_DRAFT_DATABASE_URL`. Stage the pilot objectives
first. Keep credentials outside Git. Live audits send the selected prompts
and marking keys to the configured provider. No learner records are sent.

Each run processes at most ten slots, with at most two model calls per slot,
1,500 output tokens per call and no automatic retries. These are request
limits, not a currency cap. A generation slot counts the latest English draft,
validated or approved revision of each question towards `--target` (default
three). At most one draft is added per slot per run. A second check inside
the insertion transaction protects against concurrent worker runs.

The writer receives a subject-specific prompt, objective, level and examples
to avoid. A separate model checks the answer, rubric, English, difficulty,
ambiguity, conceptual format and overlap. Similarity screening is approximate.
A failed check logs the category and discards the candidate. A successful
candidate stays a draft. The worker never executes examples or publishes,
and no scheduler runs it on deployment. Retain the JSON lines privately to
compare prompt versions, model IDs, outcomes and elapsed times.

## Independent review and calibrated automatic approval

The trusted offline pipeline in `pilot/pipeline.py` complements the candidate
worker. Two different reviewer models each solve the question **without**
seeing its key, then assess their solution against the proposed marking
criteria. No reviewer sees the other verdict. Only categorical findings,
model identifiers and evidence are recorded, not blind solutions. No model
generated code is executed.

Preview without provider calls or writes:

```sh
python -m pilot.pipeline audit --key ../private/key.json --limit 5
python -m pilot.pipeline review --limit 5
```

With a configured provider budget, `LEARNIKAL_REVIEW_MODEL` and a different
`LEARNIKAL_SECOND_REVIEW_MODEL`, use `--execute`. For the pinned pilot, repeat
the private audit in batches using `--offset`; each batch covers at most five
items and four calls per item. Keep output outside Git. The original marking
key must match the pinned digest. A clean result is only screening, not human
approval. Resolve flagged items by reviewing and staging a new immutable
revision. For newly generated content, run the existing `pilot.worker`
first; this pipeline reviews the resulting drafts. Use `--after-id` to
advance the review cursor. Review mode writes append-only evidence and does
not publish by default.

Automatic approval is intentionally restricted to newly generated conceptual English Python
3.11 items from the pilot objectives, with recorded writer provenance. The two reviewers must differ from the writer. Original pilot items and older drafts without provenance still require manual release. Set the draft model to a third distinct model. Executable examples, uncertain results,
potential duplicates and any failed criterion remain held. Supplied examples
need separately verified evidence and manual review; the auto gate cannot
certify their runtime behavior. To enable the limited automatic path:

1. Prepare private independently human-labeled held-out controls, 40–60
   distinct questions, at least 20 valid and 20 invalid. The JSON shape is
   `{"policy":"python-en-blind-concept-v3","items":[...]}`; each item contains
   `objective`, `level`, `expected_accept` (boolean), and `candidate` with
   the same five fields as the worker's Candidate. Use valid-format conceptual
   questions with deliberately incorrect or ambiguous keys among the negative
   controls, not trivial malformed JSON. Do not reuse the pilot questions.
2. Run `python -m pilot.pipeline calibrate --fixtures ../private/controls.json --execute --confirm-human-labels`
   against the dedicated staging DB (`LEARNIKAL_DRAFT_DATABASE_URL`). This
   can incur up to 240 provider calls; no retries. Require zero false accepts
   and at least 80% accepted positives. This small-sample gate is an initial
   safety threshold, not a statistical guarantee.
3. Only after a passing calibration, set `LEARNIKAL_AUTO_APPROVE=true` and run
   `python -m pilot.pipeline review --execute --approve --limit 5`.
   Both reviews and local gates must pass. Approval and evidence are atomic.
   A failed or interrupted calibration supersedes the older one; a passing
   calibration expires after seven days. Recalibrate on changes to models or
   policy. Keep the environment flag disabled on the web service.

Run these commands only as a trusted operator on an isolated content database.
The production migration installs only the evidence schema; it does not
execute a paid request, stage a question or enable automatic approval.

The v2 policy normalizes typographic punctuation in independent solutions only,
requests bounded plain ASCII prose and reports sanitized schema/field error codes.
A malformed or incomplete response still aborts calibration: no failed request
is counted as a correctly rejected negative. Previous v1 calibration records
cannot authorize v2 approval. No private marking key or raw output is logged.

The v3 reviewer defines material correctness and rubric fairness separately.
A concise rubric for a narrow task is sufficient only if it awards full credit
for the correct reasoning, accepts equivalent wording, and does not reward
wrong answers. Missing optional detail is not a failure. A new policy version
invalidates old calibration evidence.

For AI-proposed labels, keep the dataset policy as
`python-en-blind-concept-v3-DRAFT` and use the non-authorizing screen:

```sh
python -m pilot.pipeline screen --fixtures ../private/controls-draft.json --execute --workers 4
```

This processes 40–60 items with at most four requests per item, no retries,
and at most four concurrent controls. It writes no database records and
cannot authorize approval even when the numerical threshold is met. Provider
errors are unknown, not successful rejections. A trusted operator must obtain
independent human label confirmation before using the calibration command.
