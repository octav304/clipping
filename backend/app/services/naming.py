"""Export filename templates: `{campaign}_{creator}_clip_{n:03d}` and friends.

Only a fixed set of tokens is accepted, so a template can never read arbitrary attributes or produce a path.
The default reproduces the original naming exactly (campaign_creator_clip_001.mp4)."""
from __future__ import annotations

import re
import string
from datetime import date
from typing import Any

from ..utils import slugify

DEFAULT_TEMPLATE = "{campaign}_{creator}_clip_{n:03d}"
TEXT_TOKENS = {"campaign", "creator", "title", "source", "date"}
NUM_TOKENS = {"n", "id", "score", "duration"}
TOKENS = TEXT_TOKENS | NUM_TOKENS
_NUM_SPEC = re.compile(r"^0?\d{0,2}(\.\d)?[df]?$")
_LITERAL_OK = re.compile(r"[^A-Za-z0-9._-]")
MAX_STEM = 120


class TemplateError(ValueError):
    pass


def validate_template(tpl: str) -> None:
    """Raise TemplateError with a human message if the template is unusable."""
    if not tpl or not tpl.strip():
        raise TemplateError("The filename template is empty.")
    if len(tpl) > 200:
        raise TemplateError("The filename template is too long (max 200 characters).")
    has_unique = False
    try:
        parsed = list(string.Formatter().parse(tpl))
    except ValueError as e:
        raise TemplateError(f"Invalid template: {e}") from None
    for literal, field, spec, conv in parsed:
        if field is None:
            continue
        if conv:
            raise TemplateError("Conversions such as !r are not supported.")
        if field not in TOKENS:
            raise TemplateError(f"Unknown placeholder {{{field}}}. Available: " + ", ".join("{" + t + "}" for t in sorted(TOKENS)) + ".")
        if field in TEXT_TOKENS and spec:
            raise TemplateError(f"{{{field}}} does not take a format (remove ':{spec}').")
        if field in NUM_TOKENS and spec and not _NUM_SPEC.match(spec):
            raise TemplateError(f"Unsupported number format ':{spec}' for {{{field}}}. Use e.g. {{{field}:03d}}.")
        if field in ("n", "id"):
            has_unique = True
    if not has_unique:
        raise TemplateError("The template must contain {n} or {id}, otherwise clips would overwrite each other.")


def _trunc(slug: str, limit: int) -> str:
    """Shorten a slug at a word boundary (never mid-word) when possible."""
    if len(slug) <= limit:
        return slug
    cut = slug[:limit]
    if "-" in cut and slug[limit] != "-":
        cut = cut.rsplit("-", 1)[0]
    return cut.strip("-")


def _clean(s: str) -> str:
    s = _LITERAL_OK.sub("_", s)
    s = re.sub(r"[_-]{2,}", lambda m: m.group(0)[0], s)  # collapse runs left by empty tokens
    s = re.sub(r"\.{2,}", ".", s)
    return s.strip("._-")


def render_stem(tpl: str, ctx: dict[str, Any]) -> str:
    validate_template(tpl)
    values: dict[str, Any] = {
        "campaign": slugify(str(ctx.get("campaign", "")), "campaign"),
        "creator": slugify(str(ctx.get("creator", "")), "") if ctx.get("creator") else "",
        "title": _trunc(slugify(str(ctx.get("title", "")), "clip"), 40),
        "source": _trunc(slugify(str(ctx.get("source", "")).rsplit(".", 1)[0], "source"), 40),
        "date": str(ctx.get("date") or date.today().isoformat()),
        "n": int(ctx.get("n", 0)), "id": int(ctx.get("id", 0)),
        "score": float(ctx.get("score") or 0), "duration": float(ctx.get("duration") or 0),
    }
    # numeric tokens given without a spec would print floats like 71.30000 — use sane defaults
    out = []
    for literal, field, spec, _ in string.Formatter().parse(tpl):
        out.append(_LITERAL_OK.sub("_", literal))
        if field is None:
            continue
        v = values[field]
        if field in NUM_TOKENS:
            if not spec:
                spec = "d" if field in ("n", "id") else ".0f"
            if spec.endswith("d") and not isinstance(v, int):
                v = int(round(v))
            out.append(format(v, spec))
        else:
            out.append(str(v))
    stem = _clean("".join(out))[:MAX_STEM].strip("._-")
    return stem or f"clip_{values['n']:03d}"


def unique_name(stem: str, ext: str, used: set[str]) -> str:
    name, i = f"{stem}.{ext}", 2
    while name.lower() in used:
        name = f"{stem}-{i}.{ext}"
        i += 1
    used.add(name.lower())
    return name
