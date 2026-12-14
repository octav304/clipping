"""Explicit, clearly-labelled rule-based detector (no LLM). Lower quality; never selected automatically.

Scores sentence ranges from surface features only (questions, numbers, claim/story/advice markers, length).
"""
from __future__ import annotations

import re
from typing import Any

HOOK_MARKERS = re.compile(r"\b(never|always|nobody|everyone|secret|mistake|truth|why|how|what if|imagine|biggest|worst|best|"
                          r"niciodată|niciodata|mereu|nimeni|toată lumea|secretul|greșeala|greseala|adevărul|adevarul|de ce|cum|"
                          r"imaginează|imagineaza|cel mai|cea mai)\b", re.I)
STORY_MARKERS = re.compile(r"\b(i was|i remember|one day|when i|we were|then i|it happened|"
                           r"eram|îmi amintesc|imi amintesc|într-o zi|intr-o zi|când am|cand am|s-a întâmplat|s-a intamplat)\b", re.I)
ADVICE_MARKERS = re.compile(r"\b(you should|you need|you must|tip|rule|the key|make sure|"
                            r"trebuie să|trebuie sa|ar trebui|sfat|regula|cheia|fii sigur)\b", re.I)
HUMOR_MARKERS = re.compile(r"\b(haha|funny|joke|lol|laugh|glum|râs|ras|haios|bancul)\b", re.I)


def category_of(text: str) -> str:
    if HUMOR_MARKERS.search(text):
        return "humor"
    if STORY_MARKERS.search(text):
        return "story"
    if ADVICE_MARKERS.search(text):
        return "advice"
    if "?" in text:
        return "question"
    if re.search(r"\d", text):
        return "fact"
    return "other"


def propose(sents: list[dict[str, Any]], min_d: float, max_d: float, preferred: float, want: int) -> list[dict[str, Any]]:
    out = []
    n = len(sents)
    for a in range(n):
        first = sents[a]["text"]
        hook = 35 + (25 if "?" in first else 0) + (20 if HOOK_MARKERS.search(first) else 0) + (10 if re.search(r"\d", first) else 0)
        b = a
        while b < n:
            d = sents[b]["end"] - sents[a]["start"]
            if d > max_d:
                b -= 1
                break
            if d >= preferred:
                break
            b += 1
        b = min(b, n - 1)
        d = sents[b]["end"] - sents[a]["start"]
        if d < min_d or d > max_d:
            continue
        text = " ".join(s["text"] for s in sents[a:b + 1])
        story = 40 + (30 if STORY_MARKERS.search(text) else 0) + (15 if text.rstrip().endswith((".", "!", "?")) else 0)
        value = 35 + (25 if ADVICE_MARKERS.search(text) else 0) + (15 if re.search(r"\d", text) else 0)
        interest = 35 + 5 * min(6, text.count("?") + text.count("!")) + (15 if HOOK_MARKERS.search(text) else 0)
        out.append({"a": a, "b": b, "title": " ".join(first.split()[:9]).rstrip(".,;:") , "category": category_of(text),
                    "keywords": [], "hook": min(hook, 90), "context": 55, "standalone": 55, "interest": min(interest, 90),
                    "story": min(story, 90), "value": min(value, 90),
                    "rationale": "Rule-based: scored from questions, numbers, story/advice markers and length. No semantic understanding."})
    return out
