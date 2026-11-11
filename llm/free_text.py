"""parse_free_text(text) -> freeTextParsed. The ONLY function shared with Anna.

Contract: {"avoid": [...], "must": [...]} (lists of short lowercase phrases).
"""

import re

from llm import bedrock, prompts
from places.categories import KEYWORDS_TO_CATEGORY

MAX_ITEMS = 5
MAX_WORDS = 4
MAX_TEXT_CHARS = 500

NEGATIVE_RE = re.compile(r"\b(avoid|no|not|don't|dont|hate|hates|dislike|without|skip|never)\b")
EXTRA_TERMS = {"crowds", "crowded", "queues", "walking", "touristy"}


def _clean_list(values):
    out = []
    for v in values if isinstance(values, list) else []:
        if not isinstance(v, str):
            continue
        phrase = " ".join(re.sub(r"[^\w\s'-]", " ", v.lower()).split()[:MAX_WORDS])
        if phrase and phrase not in out:
            out.append(phrase)
    return out[:MAX_ITEMS]


def validate(parsed):
    """Never trust model output: force the exact contract shape."""
    parsed = parsed if isinstance(parsed, dict) else {}
    return {"avoid": _clean_list(parsed.get("avoid")), "must": _clean_list(parsed.get("must"))}


def rule_based(text):
    """Fallback without LLM: split into clauses, detect negation, keep known words.

    "I love beaches but hate museums and crowds" -> must [beaches], avoid [museums, crowds]
    """
    must, avoid = [], []
    for clause in re.split(r"[.,;!?\n]|\bbut\b|\bhowever\b", text.lower()):
        clause = clause.strip()
        if not clause:
            continue
        words = re.findall(r"[a-z']+", clause)
        hits = [w for w in words if w in KEYWORDS_TO_CATEGORY or w in EXTRA_TERMS]
        if not hits:
            continue
        target = avoid if NEGATIVE_RE.search(clause) else must
        for h in hits:
            if h not in target:
                target.append(h)
    return {"avoid": avoid[:MAX_ITEMS], "must": must[:MAX_ITEMS]}


def parse_free_text(text):
    text = (text or "").strip()[:MAX_TEXT_CHARS]
    if not text:
        return {"avoid": [], "must": []}
    parsed, _info = bedrock.converse_json(
        prompts.FREE_TEXT_SYSTEM, prompts.FREE_TEXT_USER.format(text=text), max_tokens=200, temperature=0
    )
    if parsed is None:
        return rule_based(text)
    return validate(parsed)
