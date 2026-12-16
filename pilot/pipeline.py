"""Trusted offline independent review, calibration and opt-in approval.

No learner requests, no scheduling, no model-written executable code and no
publication on ordinary deployment. Connect only to a dedicated content DB.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import psycopg
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, ValidationError, field_validator

from learnikal.evaluator import EvaluationUnavailable
from pilot.check import BANK, TASKS, require, validate, validate_key
from pilot.worker import (Candidate, Review, ReviewResponseError, context,
                          normalize_review_prose, request, similar)

POLICY = "python-en-blind-concept-v3"
MAX_BATCH = 5
# Deliberately conservative: executable examples need separate verification.
# This is a lint gate, not a proof of semantic correctness.
EXAMPLE = re.compile(r"`|>>>|[\[\]{}=;]|\b\w+\s*\(|\b(?:def|lambda|import)\s+\w+|\b(?:supplied|following|given)\s+(?:code|example|snippet)\b", re.I)


class BlindSolution(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    solution: str
    uncertain: bool
    needs_example_check: bool

    @field_validator("solution")
    @classmethod
    def bounded(cls, value):
        value = normalize_review_prose(value).strip()
        require(bool(value) and len(value) <= 1600 and value.isascii()
                and all(c.isprintable() or c in "\n\t" for c in value), "Invalid blind solution")
        return value


class IndependentReview(Review):
    needs_example_check: bool


def models(first, second):
    require(bool(first and second) and first == first.strip() and second == second.strip()
            and first.casefold() != second.casefold(), "Use two distinct reviewer models")
    return first, second


def review_one(model, spec, item, call=request):
    # The first request cannot see the candidate's reference, rubric or the other
    # reviewer's answer. The second explicitly compares the independently solved result.
    blind = call(model, BlindSolution,
                 "Solve the question independently in words. Identify ambiguity or uncertainty. "
                 "Keep the solution under 1200 ASCII characters. Set needs_example_check when a code example, executable expression or "
                 "runtime-dependent claim needs independent execution or verification.",
                 {**spec, "prompt": item.prompt})
    result = call(model, IndependentReview,
                  "Compare the independent solution to the proposed reference, alternatives "
                  "and rubric. Judge each criterion independently. Correct means the reference "
                  "and alternatives contain no material technical error. A concise answer can "
                  "be complete for a narrow question. Fair rubric means a correct answer in "
                  "ordinary language can earn full credit, including equivalent wording; "
                  "the rubric does not award full credit for a materially wrong or incomplete "
                  "answer, demand facts not asked for, or require syntax. Do not fail a simple "
                  "rubric merely for omitting an explicit score-by-score scale, extra caveats "
                  "outside the stated scenario or exhaustive lists of valid paraphrases. "
                  "Distinct compares the prompt with the supplied avoid list; an empty list "
                  "is not evidence of duplication. Objective means the actual skill is relevant, "
                  "not that the exact wording matches the objective. Apply the specified task "
                  "and level. Treat substantive uncertainty as failure. Flag any supplied "
                  "example or runtime-dependent result that requires execution. "
                  "Do not accept merely because the proposed key agrees with itself.",
                  {**spec, "candidate": item.model_dump(), "independent_solution": blind.solution})
    issues = [key for key, value in result.model_dump().items()
              if key != "needs_example_check" and not value]
    if blind.uncertain:
        issues.append("blind_uncertainty")
    if blind.needs_example_check or result.needs_example_check:
        issues.append("example_check_required")
    return sorted(issues)


def review_pair(first, second, spec, item, call=request):
    models(first, second)
    return {"first": review_one(first, spec, item, call),
            "second": review_one(second, spec, item, call),
            "local": ["example_check_required"] if EXAMPLE.search(item.prompt) else []}


def clean(verdict):
    return set(verdict) == {"first", "second", "local"} and all(
        isinstance(issues, list) and not issues for issues in verdict.values())


def read_calibration(bank, raw):
    require(set(raw) == {"policy", "items"} and raw["policy"] == POLICY,
            "Calibration policy mismatch")
    items = raw["items"]
    require(isinstance(items, list) and 40 <= len(items) <= 60,
            "Use 40-60 independently labeled, held-out conceptual fixtures")
    seen = []
    positives = 0
    controls = []
    pilot = [q["prompt"] for q in bank["questions"]]
    for row in items:
        require(set(row) == {"objective", "level", "expected_accept", "candidate"},
                "Invalid calibration fixture")
        goal, level, expected = row["objective"], row["level"], row["expected_accept"]
        require(goal in bank["objectives"] and type(level) is int and level in TASKS
                and type(expected) is bool, "Invalid calibration label or objective")
        item = Candidate.model_validate(row["candidate"])
        require(not EXAMPLE.search(item.prompt), "Calibration is conceptual-only")
        require(not similar(item.prompt, pilot) and not similar(item.prompt, seen),
                "Calibration must be held out and distinct")
        seen.append(item.prompt)
        positives += int(expected)
        controls.append((goal, level, expected, item))
    require(positives >= 20 and len(items) - positives >= 20,
            "Need at least 20 accepted and 20 rejected human-labeled controls")
    digest = hashlib.sha256(json.dumps(raw, sort_keys=True, ensure_ascii=True).encode()).hexdigest()
    return controls, digest


def screen_controls(bank, raw, first, second, *, workers=1, call=request):
    """Non-authorizing evaluation of proposed labels, without any DB writes."""
    models(first, second)
    require(1 <= workers <= 4, "Screening supports one to four workers")
    require(raw.get("policy") == POLICY + "-DRAFT", "Use a draft-label dataset for screening")
    controls, digest = read_calibration(bank, {**raw, "policy": POLICY})

    def evaluate_control(indexed):
        index, (goal, level, expected, item) = indexed
        try:
            verdict = review_pair(first, second, context(bank, goal, level, []), item, call)
            return dict(index=index, expected_accept=expected, accepted=clean(verdict), verdict=verdict)
        except ReviewResponseError as exc:
            return dict(index=index, expected_accept=expected, accepted=None,
                        error="invalid_response", schema=exc.schema, errors=exc.errors)
        except (EvaluationUnavailable, ValidationError):
            return dict(index=index, expected_accept=expected, accepted=None, error="provider_or_validation_error")

    # Concurrency is bounded; there are no retries. Errors remain unknown, not
    # correctly rejected negatives. No calibration record is produced.
    with ThreadPoolExecutor(max_workers=workers) as executor:
        for event in executor.map(evaluate_control, enumerate(controls, 1)):
            yield event


def screen_summary(events):
    positives = sum(e["expected_accept"] for e in events)
    negatives = len(events) - positives
    accepted_positives = sum(e["expected_accept"] and e["accepted"] is True for e in events)
    accepted_negatives = sum(not e["expected_accept"] and e["accepted"] is True for e in events)
    errors = sum(e["accepted"] is None for e in events)
    return dict(positives=positives, negatives=negatives, accepted_positives=accepted_positives,
                accepted_negatives=accepted_negatives, errors=errors,
                numerical_gate=errors == 0 and positives >= 20 and negatives >= 20
                and accepted_negatives == 0 and accepted_positives * 5 >= positives * 4,
                authorization=False)


def calibration(conn, first, second):
    # Only the newest matching attempt matters; never fall back to an older pass.
    row = conn.execute(
        """SELECT id, accepted_negatives=0 AND accepted_positives*5>=positives*4
                  AND created_at>=now()-interval '7 days' AS eligible
           FROM content_calibration
           WHERE policy=%s AND reviewer_a=%s AND reviewer_b=%s ORDER BY id DESC LIMIT 1""",
        (POLICY, first, second)).fetchone()
    return row[0] if row and row[1] else None


def calibrate(conn, bank, raw, first, second, call=request):
    models(first, second)
    controls, digest = read_calibration(bank, raw)
    # A run that fails partway through must not authorize any future approval.
    # Record a failed attempt first, then append the finished measurement.
    # There is no network call while a database transaction is held.
    require(conn.autocommit, "Use an autocommit connection for review work")
    p = sum(expected for _, _, expected, _ in controls)
    n = len(controls) - p
    values = (POLICY, first, second, digest, p, n)
    sql = """INSERT INTO content_calibration
             (policy,reviewer_a,reviewer_b,fixture_digest,positives,negatives,
              accepted_positives,accepted_negatives)
             VALUES (%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id"""
    # Session-level lock serializes calibration attempts for all model pairs.
    conn.execute("SELECT pg_advisory_lock(60156803)")
    try:
        conn.execute(sql, (*values, 0, n))
        true_accept, false_accept = 0, 0
        for goal, level, expected, item in controls:
            accepted = clean(review_pair(first, second, context(bank, goal, level, []), item, call))
            true_accept += int(expected and accepted)
            false_accept += int(not expected and accepted)
        rid, = conn.execute(sql, (*values, true_accept, false_accept)).fetchone()
        return dict(calibration_id=rid, positives=p, negatives=n,
                    accepted_positives=true_accept, accepted_negatives=false_accept,
                    eligible=false_accept == 0 and true_accept * 5 >= p * 4)
    finally:
        conn.execute("SELECT pg_advisory_unlock(60156803)")


def audit(bank, key, first, second, offset, limit, call=request):
    validate_key(bank, key)
    require(0 <= offset < len(bank["questions"]) and 1 <= limit <= MAX_BATCH,
            "Invalid audit batch")
    for q in bank["questions"][offset:offset+limit]:
        examples = [other["prompt"] for other in bank["questions"]
                    if other["objective"] == q["objective"] and other["level"] == q["level"]
                    and other["id"] != q["id"]]
        item = Candidate(prompt=q["prompt"], **key["items"][q["id"]])
        verdict = review_pair(first, second, context(bank, q["objective"], q["level"], examples), item, call)
        yield dict(question=q["id"], policy=POLICY, verdict=verdict,
                   status="screened" if clean(verdict) else "held")


def drafts(conn, after, limit):
    return conn.execute(
        """SELECT r.id,q.objective_id,o.goal,r.difficulty,r.task,r.technology,
                  r.prompt,r.reference,r.alternative,r.mistake,r.rubric
           FROM content_revision r JOIN content_question q ON q.id=r.question_id
           JOIN content_objective o ON o.id=q.objective_id
           JOIN content_status s ON s.id=r.id
           WHERE r.id>%s AND r.language='en' AND s.state='draft'
           AND NOT EXISTS (SELECT 1 FROM content_revision newer WHERE newer.question_id=r.question_id
                           AND newer.language=r.language AND newer.revision>r.revision)
           ORDER BY r.id LIMIT %s""", (after, limit)).fetchall()


def record(conn, rid, first, second, verdict, publish=False):
    models(first, second)
    with conn.transaction():
        # Shared lock prevents publishing while calibration is in progress.
        # This is held only during a database transaction, never model inference.
        conn.execute("SELECT pg_advisory_xact_lock_shared(60156803)")
        conn.execute("SELECT pg_advisory_xact_lock(60156802)")
        row = conn.execute(
            """SELECT r.question_id,r.language,r.revision,r.prompt,r.difficulty,r.task,r.technology,
                      q.objective_id,o.goal,r.reference,r.alternative,r.mistake,r.rubric
               FROM content_revision r JOIN content_question q ON q.id=r.question_id
               JOIN content_objective o ON o.id=q.objective_id
               WHERE r.id=%s FOR UPDATE OF r""", (rid,)).fetchone()
        if not row:
            return "missing"
        qid, language, revision, prompt, level, task, tech, goal, objective, reference, alternative, mistake, rubric = row
        conn.execute("SELECT id FROM content_question WHERE id=%s FOR UPDATE", (qid,))
        state = conn.execute("SELECT state FROM content_status WHERE id=%s", (rid,)).fetchone()
        latest = conn.execute(
            """SELECT max(revision) FROM content_revision WHERE question_id=%s AND language=%s""",
            (qid, language)).fetchone()[0]
        if state[0] != "draft" or latest != revision:
            return "changed"
        local = verdict.setdefault("local", [])
        if EXAMPLE.search(prompt) and "example_check_required" not in local:
            local.append("example_check_required")
        if publish:
            bank = json.loads(BANK.read_text(encoding="utf-8"))
            if (language != "en" or goal not in bank["objectives"]
                    or objective != bank["objectives"][goal] or task != TASKS.get(level)
                    or tech != "Python 3.11"):
                local.append("outside_calibrated_scope")
            try:
                Candidate(prompt=prompt,reference=reference,alternative=alternative,
                          mistake=mistake,rubric=rubric)
            except (ValidationError, ValueError):
                local.append("candidate_validation")
            provenance = conn.execute(
                "SELECT writer_model FROM content_generation_evidence WHERE revision_id=%s",
                (rid,)).fetchone()
            if not qid.startswith("generated.") or not provenance:
                local.append("manual_release_required")
            elif provenance[0].casefold() in (first.casefold(), second.casefold()):
                local.append("writer_cannot_review")
            others = conn.execute(
                """SELECT r.prompt FROM content_revision r WHERE r.language='en'
                   AND r.question_id<>%s AND NOT EXISTS (SELECT 1 FROM content_revision newer
                     WHERE newer.question_id=r.question_id AND newer.language=r.language
                     AND newer.revision>r.revision)""", (qid,))
            if similar(prompt, (r[0] for r in others)) and "duplicate" not in local:
                local.append("duplicate")
        cal = calibration(conn, first, second) if publish else None
        evidence, = conn.execute(
            """INSERT INTO content_review_evidence
               (revision_id,policy,reviewer_a,reviewer_b,verdict,calibration_id)
               VALUES (%s,%s,%s,%s,%s,%s) RETURNING id""",
            (rid, POLICY, first, second, Jsonb(verdict), cal)).fetchone()
        if not clean(verdict):
            return "held"
        if not publish:
            return "screened"
        if not cal or os.getenv("LEARNIKAL_AUTO_APPROVE") != "true":
            return "approval_blocked"
        reason = f"Offline policy {POLICY}; evidence {evidence}; calibration {cal}"
        for action, actor in (("validate", "quality-pipeline"),
                              ("endorse", "ai:"+first.casefold()),
                              ("approve", "ai:"+second.casefold())):
            conn.execute(
                """INSERT INTO content_decision(revision_id,actor,reason,action)
                   VALUES (%s,%s,%s,%s)""", (rid, actor, reason, action))
        return "approved"


def review_batch(conn, bank, first, second, after, limit, publish=False, call=request):
    require(conn.autocommit, "Use an autocommit connection for review work")
    models(first, second)
    require(after >= 0 and 1 <= limit <= MAX_BATCH, "Invalid review batch")
    if publish:
        require(os.getenv("LEARNIKAL_AUTO_APPROVE") == "true",
                "Automatic approval is disabled")
        require(calibration(conn, first, second), "No current passing calibration")
    for rid, goal, objective, level, task, technology, prompt, reference, alternative, mistake, rubric in drafts(conn, after, limit):
        if (goal not in bank["objectives"] or objective != bank["objectives"][goal]
                or task != TASKS.get(level) or technology != "Python 3.11"):
            verdict = {"first": [], "second": [], "local": ["outside_calibrated_scope"]}
        else:
            try:
                item = Candidate(prompt=prompt, reference=reference, alternative=alternative,
                                 mistake=mistake, rubric=rubric)
            except (ValidationError, ValueError):
                verdict = {"first": [], "second": [], "local": ["candidate_validation"]}
            else:
                examples = [r[0] for r in conn.execute(
                    """SELECT r.prompt FROM content_revision r JOIN content_question q ON q.id=r.question_id
                       WHERE q.objective_id=%s AND r.difficulty=%s AND r.language='en' AND r.id<>%s
                       ORDER BY r.id DESC LIMIT 5""", (goal, level, rid))]
                verdict = review_pair(first, second, context(bank, goal, level, examples), item, call)
                # Compare exact/near duplicates with the other latest English questions.
                # A semantic similarity check is still only approximate.
                others = conn.execute(
                    """SELECT r.prompt FROM content_revision r WHERE r.language='en' AND r.id<>%s
                       AND r.question_id<>(SELECT question_id FROM content_revision WHERE id=%s)
                       AND NOT EXISTS (SELECT 1 FROM content_revision newer
                         WHERE newer.question_id=r.question_id AND newer.language=r.language
                         AND newer.revision>r.revision)""", (rid, rid))
                if similar(prompt, (r[0] for r in others)):
                    verdict["local"].append("duplicate")
        status = record(conn, rid, first, second, verdict, publish)
        yield dict(revision_id=rid, policy=POLICY, verdict=verdict, status=status)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("audit", "screen", "calibrate", "review"))
    parser.add_argument("--key", type=Path, help="Private pinned pilot key for audit")
    parser.add_argument("--fixtures", type=Path, help="Private independently labeled held-out controls")
    parser.add_argument("--offset", type=int, default=0, help="Audit offset")
    parser.add_argument("--after-id", type=int, default=0, help="Review revision cursor")
    parser.add_argument("--limit", type=int, choices=range(1, MAX_BATCH+1), default=1)
    parser.add_argument("--workers", type=int, choices=range(1,5), default=1, help="Screen only: bounded concurrent controls")
    parser.add_argument("--confirm-human-labels", action="store_true", help="Attest independently human-reviewed calibration labels")
    parser.add_argument("--execute", action="store_true", help="Allow provider calls and evidence writes")
    parser.add_argument("--approve", action="store_true", help="Opt in to calibrated conceptual approval")
    args = parser.parse_args()
    require(not args.approve or (args.action == "review" and args.execute),
            "--approve requires review --execute")
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    digest = validate(bank)
    first, second = os.getenv("LEARNIKAL_REVIEW_MODEL", ""), os.getenv("LEARNIKAL_SECOND_REVIEW_MODEL", "")
    if args.action == "audit":
        require(args.key, "A private pinned marking key is required")
        key = json.loads(args.key.read_text(encoding="utf-8"))
        validate_key(bank, key)
        require(0 <= args.offset < len(bank["questions"]), "Invalid audit offset")
    elif args.action in ("screen", "calibrate"):
        require(args.fixtures, "Private held-out fixtures are required")
        raw = json.loads(args.fixtures.read_text(encoding="utf-8"))
        if args.action == "screen":
            require(raw.get("policy") == POLICY + "-DRAFT", "Expected proposed draft labels")
            read_calibration(bank, {**raw, "policy": POLICY})
        else:
            read_calibration(bank, raw)
            require(not args.execute or args.confirm_human_labels,
                    "Live calibration requires independent human label confirmation")
    else:
        require(args.after_id >= 0, "Invalid revision cursor")
    if not args.execute:
        print(json.dumps({"status":"preview", "action":args.action, "policy":POLICY,
                          "bank_digest":digest, "limit":args.limit}))
        return
    models(first, second)
    require(os.getenv("LEARNIKAL_OPENAI_API_KEY"), "Missing provider configuration")
    try:
        if args.action == "audit":
            for event in audit(bank, key, first, second, args.offset, args.limit):
                print(json.dumps(event), flush=True)
            return
        if args.action == "screen":
            events = []
            for event in screen_controls(bank, raw, first, second, workers=args.workers):
                events.append(event)
                print(json.dumps(event), flush=True)
            print(json.dumps({"screen_summary":screen_summary(events)}), flush=True)
            return
        with psycopg.connect(os.environ["LEARNIKAL_DRAFT_DATABASE_URL"], autocommit=True) as conn:
            if args.action == "calibrate":
                print(json.dumps(calibrate(conn, bank, raw, first, second)), flush=True)
            else:
                for event in review_batch(conn, bank, first, second, args.after_id, args.limit, args.approve):
                    print(json.dumps(event), flush=True)
    except ReviewResponseError as exc:
        print(json.dumps({"status":"invalid_review_response", "policy":POLICY,
                          "schema":exc.schema, "errors":exc.errors}), flush=True)
        raise SystemExit(1) from None
    except (EvaluationUnavailable, ValidationError):
        print(json.dumps({"status":"provider_or_validation_error", "policy":POLICY}), flush=True)
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
