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
