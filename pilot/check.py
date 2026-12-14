"""Validate the offline Python pilot and produce blind review worksheets."""
import argparse
import csv
import hashlib
import json
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from learnikal.answer_policy import require_plain_answer

BANK = ROOT / "pilot/python.json"
TASKS = {1: "recognize", 2: "apply", 3: "diagnose", 4: "explain", 5: "defend"}


def require(condition, detail):
    if not condition:
        raise ValueError(detail)


def validate(bank):
    require(set(bank) == {"language", "version", "state", "objectives", "questions", "response_mode"},
            "Unexpected bank fields")
    require(bank["response_mode"] == "plain_language", "Only verbal responses are allowed")
    require((bank["language"], bank["version"], bank["state"]) == ("en", "3.11", "draft"),
            "Expected English Python 3.11 drafts")
    with (ROOT / "docs/subtopics-catalog.csv").open(encoding="utf-8-sig") as file:
        known = {r["subtopic_slug"] for r in csv.DictReader(file) if r["topic_slug"] == "python"}
    goals = bank["objectives"]
    counts = Counter(k.split(".")[0] for k in goals)
    require(len(counts) == 5 and set(counts.values()) == {2} and counts.keys() <= known,
            "Expected five catalog subtopics with two objectives each")
    require(len(set(goals.values())) == 10 and all(v.strip() for v in goals.values()),
            "Objectives must be distinct")
    remaining = {(f"py.{goal}.{level}.{slot}", goal, level)
                 for goal in goals for level in TASKS for slot in (1, 2, 3)}
    prompts = set()
    for q in bank["questions"]:
        require(set(q) == {"id", "objective", "level", "prompt"}, "Unexpected question fields")
        key = q["id"], q["objective"], q["level"]
        require(type(q["level"]) is int and key in remaining, f"Unexpected or repeated item {key}")
        remaining.remove(key)
        prompt = " ".join(q["prompt"].casefold().split())
        require(prompt.isascii() and len(prompt) >= 20 and prompt not in prompts,
                f"Check language or duplicate text for {key}")
        require_plain_answer(prompt)
        prompts.add(prompt)
    require(not remaining, f"Missing items {sorted(remaining)}")
    return hashlib.sha256(json.dumps(bank, sort_keys=True).encode()).hexdigest()


def worksheet(bank, revision):
    # Rotate the slot across levels and objectives. Every reviewer gets the same tasks.
    lines = ["# Python 3.11 independent review", "", f"Bank SHA-256 `{revision}`", "",
             "Reviewer ID and date", "", "Use plain language only. Work independently. Record the result and reasoning",
             "before comparing with the key. Flag any ambiguity or level mismatch.", ""]
    goals = sorted(bank["objectives"])
    for q in bank["questions"]:
        slot = 1 + (goals.index(q["objective"]) + q["level"]) % 3
        if q["id"].endswith(f".{slot}"):
            lines.extend([f"## {q['id']}", "", q["prompt"], "", "My solution", "",
                          "Ambiguities or concerns", ""])
    return "\n".join(lines)


def validate_key(bank, key):
    revision = validate(bank)
    require(key["revision"] == revision, "Stale answer key")
    require(set(key["items"]) == {q["id"] for q in bank["questions"]}, "Answer coverage")
    for q in bank["questions"]:
        item = key["items"][q["id"]]
        require(all(item[field].strip() for field in
                    ("reference", "alternative", "mistake", "rubric")), q["id"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worksheet", type=Path)
    parser.add_argument("--key", type=Path)
    args = parser.parse_args()
    bank = json.loads(BANK.read_text(encoding="utf-8"))
    revision = validate(bank)
    if args.key:
        validate_key(bank, json.loads(args.key.read_text(encoding='utf-8')))
    if args.worksheet:
        with args.worksheet.open("x", encoding="utf-8") as file:
            file.write(worksheet(bank, revision))
    print("Validated 150 drafts", revision)


if __name__ == "__main__":
    main()
