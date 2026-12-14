"""End-to-end run against a live server using REAL files and FFmpeg.
usage: python tests/e2e.py http://localhost:8765 /path/to/fixtures
Transcription is exercised via SRT import (Whisper weights can't be fetched in the sandbox); analysis uses the
explicit rule-based mode because no LLM key is available here. Everything else is the production path."""
import sys, time, json, zipfile, io
import httpx

BASE, FX = sys.argv[1], sys.argv[2]
c = httpx.Client(base_url=BASE, timeout=120)

def wait(job_ids, timeout=600):
    t0 = time.time()
    while time.time() - t0 < timeout:
        js = [c.get(f"/api/jobs/{i}").json() for i in job_ids]
        if all(j["status"] in ("succeeded", "failed", "cancelled") for j in js):
            return js
        time.sleep(1)
    raise SystemExit("timeout waiting for jobs")

def step(msg): print(f"\n== {msg}")

step("create campaign")
camp = c.post("/api/campaigns", json={"name": "Money Talks", "creator": "Andrei", "hashtags": ["fyp", "bani"], "mentions": ["andrei"],
    "min_duration": 15, "max_duration": 45, "preferred_duration": 28, "target_clips": 5, "requirements": "No copyrighted music\nMust be original audio",
    "allowed_source": "Podcast episodes published by the creator"}).json()
print(camp["id"], camp["hashtags"], camp["mentions"])
cid = camp["id"]

step("upload video")
with open(f"{FX}/single_face.mp4", "rb") as f:
    v = c.post(f"/api/campaigns/{cid}/videos", files={"file": ("single_face.mp4", f, "video/mp4")}, params={"source_confirmed": "true"}).json()
vid = v["id"]
for _ in range(60):
    v = c.get(f"/api/videos/{vid}").json()
    if v["import_status"] in ("done", "failed"): break
    time.sleep(1)
print({k: v[k] for k in ("import_status", "duration", "width", "height", "fps", "has_audio", "size_bytes")}, v["thumbnail_url"])
assert v["import_status"] == "done"
assert c.get(v["thumbnail_url"]).status_code == 200
for _ in range(60):
    v = c.get(f"/api/videos/{vid}").json()
    if v["proxy_status"] in ("done", "failed"): break
    time.sleep(1)
print("proxy:", v["proxy_status"])

step("analysis without any LLM must fail loudly (no silent fake results)")
r = c.post(f"/api/videos/{vid}/analyze", json={})
print(r.status_code, r.json())
assert r.status_code == 412

step("import SRT transcript")
with open(f"{FX}/talk.srt", "rb") as f:
    t = c.post(f"/api/videos/{vid}/transcript/import", files={"file": ("talk.srt", f, "text/plain")}, params={"language": "ro"}).json()
print(t["provider"], t["word_timing"], len(t["segments"]), "segments")

step("analyze (explicit rules provider)")
jobs = c.post(f"/api/videos/{vid}/analyze", json={"llm_provider": "rules", "target_clips": 5}).json()
js = wait([j["id"] for j in jobs])
print([(j["type"], j["status"], j["message"]) for j in js])
assert all(j["status"] == "succeeded" for j in js), [j["error"] for j in js]
cands = c.get("/api/candidates", params={"video_id": vid}).json()
print(len(cands), "candidates; top:", [(x["title"][:35], x["score"], round(x["duration"], 1), x["recommended"]) for x in cands[:3]])
assert cands and all(15 <= x["duration"] <= 45 for x in cands)

step("approve recommended + generate")
print(c.post("/api/candidates/bulk", json={"video_id": vid, "action": "approve_recommended"}).json())
clips = c.post("/api/candidates/generate", json={"video_id": vid}).json()
print(len(clips), "clips queued", [x["number"] for x in clips])
t0 = time.time()
while time.time() - t0 < 600:
    cl = c.get("/api/clips", params={"campaign_id": cid}).json()
    if all(x["status"] in ("ready", "failed") for x in cl): break
    time.sleep(2)
print([(x["number"], x["status"], x["out_width"], x["out_height"], x["out_duration"]) for x in cl])
for x in cl:
    if x["status"] == "failed": print("FAILED:", x["error"])
assert all(x["status"] == "ready" for x in cl)
assert all((x["out_width"], x["out_height"]) == (1080, 1920) for x in cl)

step("compliance (must not claim compliance when unverified)")
comp = cl[0]["compliance"]
print(comp["status"], comp["failed"], comp["unverified"], [(k["id"], k["status"]) for k in comp["checks"]])
assert comp["status"] != "pass"

step("edit a clip: viral captions + silence removal, rerender")
x = cl[0]
c.patch(f"/api/clips/{x['id']}", json={"settings": {"captions": {"preset": "viral"}, "audio": {"remove_silence": True}, "title": {"enabled": True}}, "approval": "approved"})
r = c.post(f"/api/clips/{x['id']}/render").json()
wait([r["job_id"]]) if r.get("job_id") else None
time.sleep(1)
x2 = c.get(f"/api/clips/{x['id']}").json()
print(x2["status"], x2["out_duration"], x2["needs_render"], x2["settings"]["captions"]["preset"])

step("export zip with custom settings")
e = c.post("/api/exports", json={"campaign_id": cid, "settings": {"resolution": 720, "crf": 26}}).json()
wait([e["job_id"]])
e = c.get(f"/api/exports/{e['id']}").json()
print(e["status"], e["filename"], e["size_bytes"], e["error"])
assert e["status"] == "ready"
z = zipfile.ZipFile(io.BytesIO(c.get(e["download_url"]).content))
print(z.namelist())
print(z.read("manifest.csv").decode()[:300])
open("/tmp/export_test.zip", "wb").write(c.get(e["download_url"]).content)
print("\nE2E OK")
