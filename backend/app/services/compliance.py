"""Campaign compliance checker.

Principle: never claim compliance that was not verified. Each check is one of
  pass    – verified automatically (or confirmed by the user for manual items)
  fail    – verified and violates the requirement
  pending – cannot be verified yet (e.g. clip not rendered)
  manual  – cannot be verified by software; needs a human tick
Overall status is `pass` only when *every* check is `pass`.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from .. import models as m

EPS = 0.06


def requirement_items(campaign: m.Campaign) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    if (campaign.allowed_source or "").strip():
        items.append(("source:allowed", f"Source material matches campaign rule: “{campaign.allowed_source.strip()}”"))
    for i, line in enumerate(l.strip(" -•\t") for l in (campaign.requirements or "").splitlines()):
        if line:
            items.append((f"req:{i}", line))
    return items


def check_clip(db: Session, campaign: m.Campaign, clip: m.Clip) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []

    def add(cid: str, label: str, status: str, detail: str = "") -> None:
        checks.append({"id": cid, "label": label, "status": status, "detail": detail})

    rendered = clip.status == "ready" and clip.out_duration is not None
    dur = clip.out_duration if rendered else None
    if dur is None:
        add("duration", f"Duration {campaign.min_duration:g}–{campaign.max_duration:g}s", "pending",
            f"Not rendered yet (planned length {clip.end - clip.start:.1f}s).")
    elif dur < campaign.min_duration - EPS or dur > campaign.max_duration + EPS:
        add("duration", f"Duration {campaign.min_duration:g}–{campaign.max_duration:g}s", "fail", f"Rendered clip is {dur:.1f}s.")
    else:
        add("duration", f"Duration {campaign.min_duration:g}–{campaign.max_duration:g}s", "pass", f"{dur:.1f}s")

    try:
        aw, ah = (int(x) for x in campaign.aspect_ratio.split(":"))
    except Exception:
        aw, ah = 9, 16
    if rendered and clip.out_width and clip.out_height:
        ok = abs(clip.out_width / clip.out_height - aw / ah) <= 0.01 * (aw / ah)
        add("aspect", f"Aspect ratio {campaign.aspect_ratio}", "pass" if ok else "fail",
            f"Output is {clip.out_width}×{clip.out_height}.")
    else:
        add("aspect", f"Aspect ratio {campaign.aspect_ratio}", "pending", "Not rendered yet.")

    post = (clip.post_text or "")
    low = post.lower()
    for tag in campaign.hashtags or []:
        if not post.strip():
            add(f"tag:{tag}", f"Hashtag {tag}", "fail", "Post text is empty — add it to the post text.")
        else:
            add(f"tag:{tag}", f"Hashtag {tag}", "pass" if tag.lower() in low else "fail",
                "" if tag.lower() in low else "Missing from post text.")
    for men in campaign.mentions or []:
        if not post.strip():
            add(f"men:{men}", f"Mention {men}", "fail", "Post text is empty — add it to the post text.")
        else:
            add(f"men:{men}", f"Mention {men}", "pass" if men.lower() in low else "fail",
                "" if men.lower() in low else "Missing from post text.")

    video = clip.video
    add("source", "Source confirmed as authorised", "pass" if (video and video.source_confirmed) else "fail",
        "" if (video and video.source_confirmed) else "You have not confirmed this source video is allowed for the campaign.")

    qc = getattr(clip, "qc", None)
    if rendered and qc and not qc.get("error"):
        errs = [i for i in qc.get("issues", []) if i.get("severity") == "error"]
        add("tech", "Technical quality check", "fail" if errs else "pass",
            "; ".join(f"{i['label']}: {i['detail']}" for i in errs) if errs else
            (f"{qc.get('warnings', 0)} warning(s) — see the quality panel." if qc.get("warnings") else "No problems found."))

    for cid, label in requirement_items(campaign):
        ticked = bool((clip.manual_checks or {}).get(cid))
        add(cid, label, "pass" if ticked else "manual", "Confirmed by you." if ticked else "Needs manual verification.")

    if any(c["status"] == "fail" for c in checks):
        overall = "fail"
    elif all(c["status"] == "pass" for c in checks):
        overall = "pass"
    else:
        overall = "unverified"
    return {
        "status": overall,
        "compliant": overall == "pass",
        "failed": sum(c["status"] == "fail" for c in checks),
        "unverified": sum(c["status"] in ("pending", "manual") for c in checks),
        "checks": checks,
    }
