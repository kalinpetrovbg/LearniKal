"""Shared guard for authored content and model replies. Never filter learner answers."""
import re
import unicodedata

ANSWER_POLICY = (
    "Every task must be fully answerable in ordinary language. Never ask the learner "
    "to write, edit, complete, execute or submit code, pseudocode, queries, commands, "
    "signatures or tests. A correct explanation or predicted outcome earns full credit "
    "without syntax. Never penalize missing code. Existing examples are for reading only."
)

# Reject common direct requests. This is a lint check, not semantic approval.
_REQUEST = re.compile(
    r"\b(?:implement|reimplement|refactor|pseudocode|pseudo-code|"
    r"имплементирай\w*|рефакторирай\w*|псевдокод\w*)\b"
    r"|\b(?:write|rewrite|type|enter|submit|provide|give|show|supply|create|build|"
    r"design|define|declare|complete|fill in|finish|modify|edit|fix|correct|repair|"
    r"run|execute|paste|generate|produce|construct|compose|develop|debug)"
    r"\b[^.?!]{0,80}\b(?:code|snippet|program|implementation|function|method|"
    r"class|script|query|sql|command|expression|signature|tests?|loop|algorithm|"
    r"missing lines?|blanks?|regex|regular expression|decorator|generator|lambda)\b"
    r"|\b(?:напиш|напишет|пиш|допиш|пренапиш|създай|създайте|реализирай|"
    r"поправ|допълн|довърш|изпълн|промен|покаж|дай|дайте|добав|дефинирай|"
    r"въвед|постав|генерирай)\w*\b[^.?!]{0,80}\b(?:код|функци|метод|клас|"
    r"програм|заявк|израз|тест|скрипт|команд|алгорит|цикъл|декоратор|sql)\w*\b"
    r"|\b(?:fill in the blanks?|code up|code a|code an|solve (?:this )?in python)\b"
)


def require_plain_answer(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text).casefold()
    normalized = " ".join(normalized.replace("\u200b", "").split())
    if _REQUEST.search(normalized):
        raise ValueError("Ask for an explanation or predicted result in words only.")
    return text
