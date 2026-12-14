# Python pilot review

The JSON contains 150 English drafts for Python 3.11. Each ID identifies a
catalog subtopic, objective, level and slot. The five levels cover recognition,
application, repair, design and defense. Run each example in isolation with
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

No command here approves, imports or serves content. A passing check cannot
substitute for independent review. Future publication requires private
server-side storage of solutions and an approved revision.
