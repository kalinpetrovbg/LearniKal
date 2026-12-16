# LearniKal question quality roadmap

[Home](README.md) · [Topic catalog](docs/subtopics-catalog.md)

## Product goal

A student should receive a specific, answerable question in English, get consistent feedback and know which skill to practice next.
Lessons are English only. The interface may be English or Bulgarian.

## Permanent answer policy

Every question, follow-up, hint and assessment must allow a full
answer in ordinary language. Never ask learners to write, complete, repair,
execute or submit code, pseudocode, tests, commands or queries. Reading a
supplied example and predicting a result is allowed. Assess reasoning and
outcomes without requiring syntax. Reject a task that violates this rule at
any difficulty, even if its other quality checks pass. Apply the same rule to
future generation prompts, reviews and automated approval. Pattern matching
alone cannot certify a task as compliant.

## Why reset the bank?

The previous import files contained 17,875 distinct questions. All contained
Cyrillic text. Of those, 12,975 matched 25 generic templates after topic
substitution. These figures describe repository inputs, not production row
counts. Translating those templates would carry their ambiguity into English.

## 0. Remove the old bank

**Completed on 14 December 2026.** The [production deployment](https://github.com/kalinpetrovbg/LearniKal/actions/runs/49319288139)
removed all 20,437 questions, including 17,875 active and 2,562 inactive
rows. A separate read after commit returned zero questions. Counts for users,
topics, subtopics, subscriptions, attempts and answers were unchanged.
The answer history check confirmed the original scores. The reset command
was removed from the deployment workflow after verification.

A separate [maintenance run](https://github.com/kalinpetrovbg/LearniKal/actions/runs/49321915817)
cleared the test accounts' attempts and scores after the bank reset. A new
database connection verified zero questions, attempts and answers, with
account roles and access unchanged. Routine deployments retain learner history.

- Inspect the live question count, dependencies and a digest of the current
  rows. Avoid exporting question text, answers or personal details.
- Remove active and inactive legacy questions, CSV banks and their dedicated
  generators and importers. Keep the question schema, topics, subtopics,
  accounts, subscriptions, attempts, scores and answer history.
- Close unfinished attempts without scoring. An old answer may have no
  question link. Exclude these answers from new adaptive decisions.
- Verify zero old questions, unchanged history counts and a healthy portal.
  An empty catalog must give a clear message without invoking the AI provider.

**Exit check** A second deployment cannot delete new questions or restore
the old bank. New lessons remain unavailable until approved content exists.

## 1. Pilot a reviewed English bank

**Automated screening completed on 14 December 2026.** The [offline Python pilot](pilot/README.md) contains
150 English drafts. [Two AI reviews](docs/pilot-review.md) agreed on a clean
screen for 35, flagged 54 in both runs and diverged on 61. Review the 14
shared reference concerns first. Independent human review is still pending.
No draft has been published. The [prompt-only follow-up](docs/pilot-prompt-followup.md) identifies concrete wording concerns for the private marking-key review; it is not an answer-key audit.

Start with Python. Cover five subtopics with two distinct learning objectives
each and three questions per objective at each of the five difficulty levels. The
initial target is 150 reviewed items, including level 2 for new learners.

| Level | Observable task | Python example |
|---|---|---|
| 1 | Recognize a concept | Identify when Python evaluates a default argument. |
| 2 | Apply it to a short example | Predict two calls to a function with a shared default list. |
| 3 | Diagnose a bug | Explain why state leaks between requests. |
| 4 | Compare options | Explain when callers should share state. |
| 5 | Defend a design | Explain concurrency risks and likely failure cases. |

Each item needs a precise objective, language, difficulty, question type,
technology version where relevant, reference solution, accepted alternatives,
common mistakes and a scoring rubric. Store solutions and rubrics server-side.
Keep the first release small enough for a human to solve every item.

**Exit check** For each pilot objective, two reviewers independently solve a
sample and agree on the expected outcome. No unresolved ambiguity, missing
rubric or failed code test can reach the learner. Publish only covered topics.

## 2. Connect reviewed English lessons to the portal

The portal uses approved English revisions for new practice and review.
A session keeps its revision across reloads. New approvals do not change
an open question. The interface language never selects lesson content.
Hints, explanations and grading feedback use English. No translation mode
is available. A missing English question leaves the pool empty.

Learners can report unclear, incorrect, misclassified, non-English or
coding-required questions. The admin panel shows topic coverage, starter
counts and reported revisions. Decisions to reject or retire require a reason.
Independent endorsement and approval remain restricted to trusted operators.

**Exit check** Integration tests cover exclusion of drafts and other languages,
resuming an older version, weak-question review, ownership, reports, retirement
and hidden scoring criteria. Verify the first human-reviewed batch with a new
learner account before opening the pilot.

## 3. Generate candidates in the background

**Python worker available for staging.** The [offline worker](pilot/README.md#offline-candidate-worker)
can audit the pinned pilot or fill sparse slots with drafts. It has request
limits, separate writer and reviewer models and duplicate checks. Two paid pilot checks produced a private comparison table. A separate [independent review pipeline](pilot/README.md#independent-review-and-calibrated-automatic-approval) now records blind two-model reviews and provides a fail-closed, opt-in automatic approval gate for newly generated conceptual English Python items with writer provenance; original pilot drafts still require manual release. It requires a passing recent human-labeled calibration; supplied examples stay held. Production automatic publication remains disabled. Pending work includes real human calibration, resolving the private pilot review queue, worker cost accounting, isolated example checks and scheduling. Calibrate acceptance rules on held-out examples
before enabling automatic approval. A coding requirement always disqualifies
an item regardless of score.

Use versioned prompts for each subject and task type. Supply the objective,
difficulty rubric, English-only policy, technical constraints and a small set of recent
examples to avoid. Request structured output with the fields in phase 1.
Generate ahead of demand for sparse pools. Serve approved questions from
PostgreSQL. A provider outage must leave existing practice available.

Validate the schema, language, objective alignment, answerability and level.
Check exact and semantic duplicates. Verify supplied examples internally in isolated workers with
resource limits, no network and no credentials. Route disagreements and
uncertain results to a reviewer. Cap retries and spend per batch. Record
model and prompt versions, validation failures, cost and time per accepted item.

**Exit check** A repeated batch produces no duplicate published items.
Rejected candidates never enter selection. An exhausted pool shows a clear
empty state. A generation failure cannot block an active lesson.

## 4. Evaluate consistently and adapt by skill

Evaluate against the pinned reference and rubric. Distinguish a wrong
concept from unclear wording. Test correct alternatives and partial credit
against a human-scored set before using AI scores to change difficulty.
Track mastery by objective with recency, attempts, hints and uncertainty.
Use a learner's recurring mistakes to schedule targeted follow-up questions
and spaced review. Keep a path for exploring unfamiliar subjects.

**Exit check** A learner who struggles with closures receives focused
practice before harder decorator tasks. Old unlinked scores never count as
evidence of mastery. Equivalent explanations receive comparable scores.

## 5. Expand only after measuring the pilot

Measure learner flags, skips, repeats, grading disagreements, completion,
improvement on unseen questions, latency and cost. Review by objective,
language and difficulty. Set thresholds before expanding each subject.
Pause a failing prompt version and retire defective items without changing
historical scores. Extend coverage across the catalog in reviewed batches.

### Calibration troubleshooting

The six-case live preflight on 16 December (run 49764453938) accepted the first positive and stopped on a ValidationError at the first negative. Its exact failing field was not logged. The v2 policy adds sanitized validation diagnostics and accepts common typographic English punctuation in blind solutions. It does not relax verdict validation or count provider failures as successful rejections. Fresh independent labels and a complete passing calibration are still required.

The v2 repeat (run 49785946316) completed all six synthetic controls with zero validation errors, 2/3 proposed positives accepted and 0/3 negatives accepted. V3 defines substantive rubric defects separately from missing optional detail and adds a bounded non-authorizing draft-label screen. Human-reviewed held-out calibration remains required.
