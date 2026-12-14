from types import SimpleNamespace as NS

from app.services.compliance import check_clip, requirement_items
from app.utils import clip_filename, deep_merge, slugify


def campaign(**kw):
    base = dict(min_duration=15, max_duration=45, aspect_ratio="9:16", hashtags=[], mentions=[], allowed_source="", requirements="")
    base.update(kw)
    return NS(**base)


def clip(**kw):
    base = dict(status="ready", out_duration=30.0, out_width=1080, out_height=1920, start=0.0, end=30.0, post_text="",
                manual_checks={}, video=NS(source_confirmed=True))
    base.update(kw)
    return NS(**base)


def status(res, cid):
    return next(c["status"] for c in res["checks"] if c["id"] == cid)


def test_clean_clip_is_compliant_only_when_everything_verified():
    res = check_clip(None, campaign(), clip())
    assert res["status"] == "pass" and res["compliant"] is True


def test_free_text_requirements_are_never_auto_passed():
    c = campaign(requirements="No copyrighted music\nShow face in first 3 seconds")
    res = check_clip(None, c, clip())
    assert res["status"] == "unverified" and res["compliant"] is False and res["unverified"] == 2
    ticked = check_clip(None, c, clip(manual_checks={"req:0": True, "req:1": True}))
    assert ticked["status"] == "pass"


def test_unrendered_clip_is_pending_not_pass():
    res = check_clip(None, campaign(), clip(status="rendering", out_duration=None, out_width=None, out_height=None))
    assert res["compliant"] is False and status(res, "duration") == "pending" and status(res, "aspect") == "pending"


def test_duration_aspect_hashtag_mention_and_source_failures():
    res = check_clip(None, campaign(hashtags=["#fyp"], mentions=["@creator"]),
                     clip(out_duration=60, out_width=1920, out_height=1080, post_text="hello", video=NS(source_confirmed=False)))
    assert res["status"] == "fail"
    for cid in ("duration", "aspect", "tag:#fyp", "men:@creator", "source"):
        assert status(res, cid) == "fail", cid
    ok = check_clip(None, campaign(hashtags=["#fyp"], mentions=["@creator"]), clip(post_text="Nice #FYP @Creator"))
    assert ok["status"] == "pass"   # case-insensitive match


def test_empty_post_text_fails_required_tags():
    assert status(check_clip(None, campaign(hashtags=["#a"]), clip(post_text="  ")), "tag:#a") == "fail"


def test_requirement_items_skip_blank_and_strip_bullets():
    items = requirement_items(campaign(requirements="- one\n\n • two\n", allowed_source="Official episodes"))
    assert [i[0] for i in items] == ["source:allowed", "req:0", "req:2"] or [i[1] for i in items][1:] == ["one", "two"]


def test_slug_and_filename_romanian():
    assert slugify("Ștefan & Țara Ă!") == "stefan-tara-a"
    assert clip_filename("Money Talks", "Andrei", 7) == "money-talks_andrei_clip_007.mp4"
    assert clip_filename("Money Talks", "", 12, "webm") == "money-talks_clip_012.webm"


def test_deep_merge_does_not_mutate():
    a = {"x": {"y": 1, "z": 2}, "k": 1}
    b = deep_merge(a, {"x": {"y": 9}})
    assert b == {"x": {"y": 9, "z": 2}, "k": 1} and a["x"]["y"] == 1
