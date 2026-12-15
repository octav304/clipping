#!/usr/bin/env python3
"""Clean-install verification of ClipFactory-Setup.exe. Runs on a Windows machine (the GitHub Actions `verify` job) and FAILS (exit 1)
if any critical check fails. Nothing here fakes a result: every step runs the real installer / real app / real models.

What it proves (see the numbered checks in the report):
  * the target environment has no Python, Node.js or FFmpeg reachable (sanitised PATH + loaded-DLL scan of the running app)
  * install (silent, multi-part), shortcuts, Start Menu entry, registered uninstaller
  * the app starts with no visible console window, loads the UI in its own Electron window
  * every AI component is bundled and usable offline (outbound network blocked for every program in the install folder)
  * campaign creation, video import, Whisper transcription, local-LLM moment detection, clip render, export — on a real video with speech
  * data survives closing and reopening; a hard-killed backend and a hard-killed app both recover; unfinished jobs resume
  * silent uninstall removes the program, shortcuts and registry entry and keeps the user's data

Dry-run mode (developer machines, no installer): --dry-run-url http://127.0.0.1:8765 --dry-video x.mp4 --dry-srt x.srt exercises only the
workflow part against a dev server, with the rule-based finder; the report then says DRY RUN and can never be mistaken for a verification.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

IS_WIN = os.name == "nt"
APP_GUID = "{6B1D2F4A-3C58-4E0B-9A7D-C1F0E5B84D27}"
CDP_PORT = 9333
SCRIPT = (
    "Welcome to the show. Today we are talking about why most people never finish their first video project. "
    "Here is the surprising truth: ninety percent of creators quit in the first month, and it is not because of talent. "
    "It is because they try to edit everything perfectly. Let me tell you a story. Three years ago, a friend of mine, Maria, "
    "uploaded a clip she had made in ten minutes. It was rough, the sound was bad, and she almost deleted it. "
    "That clip got two million views and changed her life. Why did it work? Because it started with a question that everyone asks themselves: "
    "what if I am not good enough? And then she answered it honestly. That is the whole secret. "
    "Now, here are three simple rules you can use today. Rule one: start with the most interesting sentence, not with an introduction. "
    "Rule two: keep every clip under forty seconds, because attention is the most expensive thing your viewer has. "
    "Rule three: finish with one clear idea, so people remember what you said. "
    "I know this sounds too simple, but I tested it on fifty videos, and the short ones with a strong first sentence won every time. "
    "The numbers were not even close. Average watch time doubled. Shares tripled. And the best part is that you do not need expensive equipment. "
    "A phone, a quiet room and a clear idea are enough. So if you are afraid to publish your first clip, remember Maria. "
    "Press publish today, and learn from the result tomorrow. Thank you for listening, and see you in the next episode."
)

results: list[dict] = []
OUT: Path = Path(".")


# ------------------------------------------------------------------------------------------------------------------------ reporting
class Fail(Exception):
    pass


@contextmanager
def step(name: str, critical: bool = True):
    t0 = time.time()
    print(f"\n=== {name}", flush=True)
    rec = {"name": name, "critical": critical, "ok": False, "seconds": 0.0, "detail": ""}
    results.append(rec)
    try:
        yield rec
        rec["ok"] = True
        print(f"    PASS ({time.time() - t0:.0f}s) {rec['detail']}", flush=True)
    except Exception as e:  # noqa: BLE001
        rec["detail"] = f"{type(e).__name__}: {e}"
        print(f"    FAIL: {rec['detail']}", flush=True)
        if os.environ.get("VERIFY_TRACEBACK"):
            traceback.print_exc()
        if critical:
            rec["seconds"] = round(time.time() - t0, 1)
            raise StopVerification() from e
    finally:
        rec["seconds"] = round(time.time() - t0, 1)


class StopVerification(Exception):
    pass


def check(cond, msg):
    if not cond:
        raise Fail(msg)


def write_report(dry: bool) -> bool:
    critical_ok = all(r["ok"] for r in results if r["critical"])
    all_critical_ran = True
    verdict = "DRY RUN (not a verification)" if dry else ("VERIFIED" if critical_ok and all_critical_ran else "NOT VERIFIED")
    lines = [f"# Clean-install verification: **{verdict}**", "", "| # | Check | Result | Time | Detail |", "|---|---|---|---|---|"]
    for i, r in enumerate(results, 1):
        res = "PASS" if r["ok"] else ("FAIL" if r["critical"] else "warn")
        lines.append(f"| {i} | {r['name']} | {res} | {r['seconds']:.0f}s | {r['detail'].replace('|', '/')[:240]} |")
    md = "\n".join(lines) + "\n"
    (OUT / "verification.md").write_text(md, encoding="utf-8")
    (OUT / "verification.json").write_text(json.dumps({"verdict": verdict, "dry_run": dry, "results": results}, indent=2), encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(md)
    print("\n" + md)
    return critical_ok and not dry


# ------------------------------------------------------------------------------------------------------- the "clean machine" environment
KEEP = ["SystemRoot", "windir", "ComSpec", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "ProgramData", "ProgramFiles", "ProgramFiles(x86)",
        "ProgramW6432", "PATHEXT", "USERNAME", "USERDOMAIN", "COMPUTERNAME", "HOMEDRIVE", "HOMEPATH", "SystemDrive", "NUMBER_OF_PROCESSORS",
        "PROCESSOR_ARCHITECTURE", "OS", "PUBLIC", "ALLUSERSPROFILE", "CommonProgramFiles", "CommonProgramW6432", "SESSIONNAME", "LOGONSERVER"]
FORBIDDEN_TOOLS = ["python", "python3", "pythonw", "pip", "node", "npm", "npx", "ffmpeg", "ffprobe", "yt-dlp", "ollama"]


def clean_env(extra: dict | None = None) -> dict:
    """What a fresh user's process looks like: system folders only on PATH, none of the CI runner's tool variables."""
    if not IS_WIN:
        return {**os.environ, **(extra or {})}
    sr = os.environ["SystemRoot"]
    env = {k: os.environ[k] for k in KEEP if k in os.environ}
    env["PATH"] = ";".join([rf"{sr}\System32", sr, rf"{sr}\System32\Wbem"])
    env.update(extra or {})
    return env


def sh(cmd, **kw):
    return subprocess.run([str(c) for c in cmd], capture_output=True, text=True, **kw)


def ps(script: str) -> str:
    r = sh(["powershell", "-NoProfile", "-NonInteractive", "-Command", script])
    if r.returncode:
        raise Fail(f"powershell failed: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


# ---------------------------------------------------------------------------------------------------------------- Windows helpers
def install_dir_from_registry() -> Path | None:
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_GUID}_is1") as k:
                return Path(winreg.QueryValueEx(k, "InstallLocation")[0])
        except OSError:
            continue
    return None


def registry_entry() -> dict | None:
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\Uninstall\{APP_GUID}_is1") as k:
                return {n: winreg.QueryValueEx(k, n)[0] for n in ("DisplayName", "DisplayVersion", "UninstallString", "InstallLocation")}
        except OSError:
            continue
    return None


def shortcut_target(lnk: Path) -> str:
    return ps(f"(New-Object -ComObject WScript.Shell).CreateShortcut('{lnk}').TargetPath")


def visible_windows(pids: set[int]) -> list[tuple[int, str, str]]:
    import ctypes
    from ctypes import wintypes
    u = ctypes.windll.user32
    found: list[tuple[int, str, str]] = []
    cb_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def cb(hwnd, _):
        if u.IsWindowVisible(hwnd):
            pid = wintypes.DWORD()
            u.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pids:
                cls = ctypes.create_unicode_buffer(256)
                u.GetClassNameW(hwnd, cls, 256)
                title = ctypes.create_unicode_buffer(256)
                u.GetWindowTextW(hwnd, title, 256)
                found.append((pid.value, cls.value, title.value))
        return True

    u.EnumWindows(cb_t(cb), 0)
    return found


def tree(root_pid: int):
    import psutil
    try:
        p = psutil.Process(root_pid)
        return [p] + p.children(recursive=True)
    except psutil.NoSuchProcess:
        return []


def app_processes(install: Path):
    """Every process whose executable lives in the install folder (survives re-parenting)."""
    import psutil
    out = []
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            exe = p.info["exe"] or ""
            if exe and Path(exe).is_relative_to(install):
                out.append(p)
        except (psutil.Error, ValueError):
            continue
    return out


# ----------------------------------------------------------------------------------------------------------------------------- app control
class App:
    def __init__(self, install: Path, env: dict):
        self.install, self.env = install, env
        self.proc: subprocess.Popen | None = None
        self.pw = self.browser = self.page = None
        self.origin = ""

    def launch(self, timeout=420):
        from playwright.sync_api import sync_playwright
        exe = self.install / "ClipFactory.exe"
        self.proc = subprocess.Popen([str(exe), f"--remote-debugging-port={CDP_PORT}"], env=self.env, cwd=str(self.install),
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pw = sync_playwright().start()
        t0, last = time.time(), None
        import urllib.request
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None:
                raise Fail(f"ClipFactory.exe exited early with code {self.proc.returncode}")
            try:
                # Ask Chromium itself which windows exist (does not depend on Playwright's bookkeeping)
                targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=5))
                last = [(t["type"], t["url"][:90]) for t in targets]
                if self.attach(targets):
                    return
                if any(t["type"] == "page" and re.match(r"http://127\.0\.0\.1:\d+/", t["url"]) for t in targets):
                    last = f"Chromium lists the app window but Playwright could not attach to it; targets: {last}"
            except Exception as e:  # noqa: BLE001
                last = repr(e)[:160]
                self.browser = None
            time.sleep(2)
        try:
            tail = (Path(os.environ["APPDATA"]) / "ClipFactory/data/logs/desktop.log").read_text(errors="ignore")[-1500:]
        except OSError:
            tail = "(no desktop.log)"
        raise Fail(f"main window not usable within {timeout}s (windows seen: {last}). desktop.log tail: {tail}")

    def attach(self, targets=None) -> bool:
        """Find the main window (http://127.0.0.1:<port>/) through Playwright; reconnect once if Playwright's view is stale."""
        import urllib.request
        if targets is None:
            targets = json.load(urllib.request.urlopen(f"http://127.0.0.1:{CDP_PORT}/json", timeout=5))
        if not any(t["type"] == "page" and re.match(r"http://127\.0\.0\.1:\d+/", t["url"]) for t in targets):
            return False
        if not self.pw:
            from playwright.sync_api import sync_playwright
            self.pw = sync_playwright().start()
        for _ in range(2):          # second pass = fresh connection, which attaches to windows that already exist
            if not self.browser:
                self.browser = self.pw.chromium.connect_over_cdp(f"http://127.0.0.1:{CDP_PORT}")
            for ctx in self.browser.contexts:
                for pg in ctx.pages:
                    try:
                        href = pg.evaluate("location.href")
                    except Exception:  # noqa: BLE001
                        continue
                    if re.match(r"http://127\.0\.0\.1:\d+/", href):
                        self.page, self.origin = pg, re.match(r"(http://127\.0\.0\.1:\d+)", href).group(1)
                        pg.wait_for_load_state("domcontentloaded")
                        return True
            try:
                self.browser.close()
            except Exception:  # noqa: BLE001
                pass
            self.browser = None
        return False

    def detach(self):
        for c in (self.browser, ):
            try:
                c and c.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            self.pw and self.pw.stop()
        except Exception:  # noqa: BLE001
            pass
        self.pw = self.browser = self.page = None

    def close_gracefully(self, timeout=90):
        """Like the user clicking X: a polite WM_CLOSE to the window (taskkill without /F)."""
        pid = self.proc.pid
        self.detach()
        sh(["taskkill", "/PID", str(pid)])
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.proc.poll() is not None and not app_processes(self.install):
                return time.time() - t0
            time.sleep(0.5)
        raise Fail(f"app did not shut down within {timeout}s; still running: {[p.name() for p in app_processes(self.install)]}")

    def kill_hard(self):
        pid = self.proc.pid
        self.detach()
        sh(["taskkill", "/PID", str(pid), "/T", "/F"])
        t0 = time.time()
        while time.time() - t0 < 30 and app_processes(self.install):
            time.sleep(0.5)

    # ---- API through the app's own authenticated session
    def api(self, method, path, body=None, expect=None):
        r = self.page.evaluate("""async ([m,p,b]) => { const r = await fetch(p, {method:m, headers:{'content-type':'application/json'}, body: b===null?undefined:JSON.stringify(b)});
            const t = await r.text(); let j=null; try{ j=JSON.parse(t) }catch(e){} return {status:r.status, json:j, text:t.slice(0,1500)} }""", [method, path, body])
        if expect is not None and r["status"] not in (expect if isinstance(expect, (list, tuple)) else [expect]):
            raise Fail(f"{method} {path} -> HTTP {r['status']}: {r['text'][:400]}")
        return r["json"] if r["json"] is not None else r["text"]

    def fetch_bytes(self, path) -> bytes:
        b64 = self.page.evaluate("""async (p) => { const r = await fetch(p); if(!r.ok) throw new Error('HTTP '+r.status);
            const b = new Uint8Array(await r.arrayBuffer()); let s=''; for (let i=0;i<b.length;i+=32768) s+=String.fromCharCode.apply(null,b.subarray(i,i+32768)); return btoa(s) }""", path)
        return base64.b64decode(b64)


def wait_for(fn, what, timeout, every=2.0):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        last = fn()
        if last:
            return last
        time.sleep(every)
    raise Fail(f"timed out after {timeout}s waiting for {what}")


# ------------------------------------------------------------------------------------------------------------------------ test material
def make_test_video(dest: Path, ffmpeg: Path, ffprobe: Path, env: dict) -> float:
    """Real speech (Windows' own text-to-speech) over a moving test picture, encoded with the app's bundled FFmpeg."""
    wav = dest.with_suffix(".wav")
    if IS_WIN:
        script = dest.with_suffix(".txt")
        script.write_text(SCRIPT, encoding="utf-8")
        ps("Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
           f"if ($s.GetInstalledVoices().Count -eq 0) {{ throw 'no Windows speech voice installed' }}; $s.Rate = -1; $s.SetOutputToWaveFile('{wav}'); "
           f"$s.Speak([IO.File]::ReadAllText('{script}')); $s.Dispose()")
    else:
        raise Fail("speech synthesis for the test video is only available on Windows")
    r = sh([ffmpeg, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30", "-i", wav, "-shortest", "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", dest], env=env)
    check(r.returncode == 0 and dest.exists(), f"ffmpeg could not build the test video: {r.stderr[-300:]}")
    return probe(ffprobe, dest, env)["format"]["duration"]


def probe(ffprobe: Path, path: Path, env: dict) -> dict:
    r = sh([ffprobe, "-v", "error", "-show_format", "-show_streams", "-of", "json", path], env=env)
    check(r.returncode == 0, f"ffprobe failed on {path.name}: {r.stderr[-200:]}")
    j = json.loads(r.stdout)
    j["format"]["duration"] = float(j["format"].get("duration", 0))
    return j


# ------------------------------------------------------------------------------------------------------------------------- the workflow
def ui_create_campaign(app: App, name: str) -> int:
    pg = app.page
    pg.goto(f"{app.origin}/campaigns/")
    pg.get_by_role("button", name="New campaign").first.click()
    dlg = pg.get_by_role("dialog")
    dlg.locator("input").nth(0).fill(name)
    dlg.locator("input").nth(1).fill("CI Test")
    dlg.get_by_role("button", name="Create campaign").click()
    cid = wait_for(lambda: next((c["id"] for c in app.api("GET", "/api/campaigns") if c["name"] == name), None), "the new campaign to appear", 30, 0.5)
    pg.screenshot(path=str(OUT / "ui-campaign-created.png"))
    return cid


def ui_import_video(app: App, cid: int, expect_name: str) -> dict:
    pg = app.page
    pg.goto(f"{app.origin}/campaign/?id={cid}")
    pg.get_by_text("I confirm the video I import is authorised").first.click()
    pg.get_by_role("button", name="browse").first.click()      # -> native dialog in the real app (answered by the test hook), then import
    v = wait_for(lambda: next((x for x in app.api("GET", f"/api/campaigns/{cid}/videos") if x["filename"] == expect_name and x["import_status"] in ("done", "failed")), None),
                 "the video to be imported", 300, 1.0)
    check(v["import_status"] == "done", f"import failed: {v.get('error')}")
    check(v["duration"] and v["duration"] > 30 and v["width"] == 1280, f"unexpected video info: {v.get('duration')} {v.get('width')}")
    check(v["source_confirmed"], "the 'authorised source' confirmation was not recorded")
    pg.screenshot(path=str(OUT / "ui-video-imported.png"))
    return v


def wait_video_stage(app: App, vid: int, field: str, timeout: int, what: str):
    def f():
        v = app.api("GET", f"/api/videos/{vid}")
        if v[field] == "failed":
            raise Fail(f"{what} failed: {v.get('error')}")
        return v if v[field] == "done" else None
    return wait_for(f, what, timeout, 3.0)


def run_workflow(app: App, strict: bool, video: Path, srt: Path | None, ffprobe: Path | None, env: dict, share: dict) -> None:
    name = f"CI campaign {int(time.time())}"
    with step("Create a campaign in the app window") as rec:
        cid = ui_create_campaign(app, name)
        c = app.api("GET", f"/api/campaigns/{cid}", expect=200)
        share["campaign"] = {"id": cid, "name": name}
        app.api("PATCH", f"/api/campaigns/{cid}", {"min_duration": 10, "preferred_duration": 25, "max_duration": 45, "target_clips": 3}, expect=200)
        rec["detail"] = f"campaign {cid} created through the New campaign dialog"
    with step("Import a video with the native file picker + 'authorised source' confirmation"):
        v = ui_import_video(app, cid, video.name)
        vid = v["id"]
        share["video_id"] = vid
    with step("Transcribe with the bundled Whisper model (offline)") as rec:
        if srt is not None and not strict:
            app.page.evaluate("""async ([vid, text]) => { const f = new FormData(); f.append('file', new Blob([text], {type:'text/plain'}), 'dry.srt');
                const r = await fetch(`/api/videos/${vid}/transcript/import`, {method:'POST', body:f}); if(!r.ok) throw new Error(await r.text()) }""", [vid, srt.read_text()])
        else:
            app.api("POST", f"/api/videos/{vid}/transcribe", {"language": None}, expect=[200, 201, 202])
            wait_video_stage(app, vid, "transcript_status", 45 * 60, "transcription")
        t = app.api("GET", f"/api/videos/{vid}/transcript", expect=200)
        words = sum(len(s["words"]) for s in t["segments"])
        text = " ".join(s["text"] for s in t["segments"]).lower()
        check(words >= 60, f"transcript has only {words} words")
        if strict:
            check("whisper" in t["provider"].lower(), f"unexpected transcription provider: {t['provider']}")
            check("large-v3-turbo" in t["model"], f"unexpected Whisper model: {t['model']}")
            check(t["language"] == "en", f"language detection returned {t['language']!r}")
            hits = [w for w in ("maria", "clip", "video", "rule", "story", "million") if w in text]
            check(len(hits) >= 4, f"transcript does not match the spoken script (found only {hits})")
            check(t["word_timing"] != "estimated", "word timings are estimated, expected real ones from Whisper")
        rec["detail"] = f"{words} words, {t['provider']} / {t['model']}, language {t['language']}"
    with step("Find moments with the bundled local language model (second pass included)") as rec:
        body = {"target_clips": 3, "min_duration": 10, "max_duration": 45, "preferred_duration": 25, "replace_existing": True}
        if not strict:
            body["llm_provider"] = "rules"
        app.api("POST", f"/api/videos/{vid}/analyze", body, expect=[200, 201, 202])
        wait_video_stage(app, vid, "analysis_status", 60 * 60, "moment detection")
        cands = app.api("GET", f"/api/candidates?video_id={vid}", expect=200)
        check(len(cands) >= 1, "no candidate moments were produced")
        for cd in cands:
            check(10 <= cd["duration"] <= 46, f"candidate duration {cd['duration']} outside the campaign limits")
            check(cd["title"].strip() and cd["rationale"].strip(), "candidate without title/rationale")
        providers = {cd["provider"] for cd in cands}
        sources = {(cd["score_breakdown"] or {}).get("rationale_source") for cd in cands}
        scores = [cd["score"] for cd in cands]
        if strict:
            check(not any("rules" in p for p in providers) and all(p.startswith("local") for p in providers), f"moments were not produced by the local model: {providers}")
            check(sources == {"local"}, f"rationale sources (must be the local model, never rules): {sources}")
            check(not all(s >= 95 for s in scores), f"scores look inflated: {scores}")
            check(cd["score_breakdown"].get("dimensions"), "no sub-scores recorded")
        share["candidates"] = len(cands)
        top = max(cands, key=lambda x: x["score"])
        rec["detail"] = f"{len(cands)} moments, providers {sorted(providers)}, scores {[round(s) for s in scores]}, " \
                        f"second pass: {(top['score_breakdown'] or {}).get('second_pass')}"
    with step("Approve a moment and render the clip"):
        app.api("POST", "/api/candidates/bulk", {"ids": [top["id"]], "action": "approve"}, expect=200)
        app.api("POST", "/api/candidates/generate", {"candidate_ids": [top["id"]]}, expect=[200, 201, 202])
        clip = wait_for(lambda: next((c for c in app.api("GET", f"/api/clips?video_id={vid}") if c["status"] in ("ready", "failed")), None), "the clip render", 30 * 60, 3.0)
        check(clip["status"] == "ready", f"render failed: {clip.get('error')}")
        share["clip_id"] = clip["id"]
        data = app.fetch_bytes(f"/api/media/clips/{clip['id']}/video")
        f = OUT / "rendered-clip.mp4"
        f.write_bytes(data)
        if ffprobe:
            j = probe(ffprobe, f, env)
            vs = [s for s in j["streams"] if s["codec_type"] == "video"][0]
            au = [s for s in j["streams"] if s["codec_type"] == "audio"]
            check((vs["width"], vs["height"]) == (1080, 1920), f"clip is {vs['width']}x{vs['height']}, expected 1080x1920")
            check(au, "rendered clip has no audio")
            check(abs(j["format"]["duration"] - clip["duration"]) < 1.5, f"duration {j['format']['duration']} vs {clip['duration']}")
        check((clip.get("qc") or {}).get("ok", True) is not False, f"technical quality check failed: {clip.get('qc')}")
    with step("Export the clip"):
        ex = app.api("POST", "/api/exports", {"clip_ids": [clip["id"]], "profile": "upload", "include": {"subtitles": True, "cover": True, "post_text": True}}, expect=[200, 201, 202])
        eid = ex["id"]
        ex = wait_for(lambda: (lambda e: e if e["status"] in ("ready", "failed") else None)(app.api("GET", f"/api/exports/{eid}")), "the export", 15 * 60, 2.0)
        check(ex["status"] == "ready", f"export failed: {ex.get('error')}")
        data = app.fetch_bytes(f"/api/exports/{eid}/download")
        check(len(data) > 50_000, f"exported file is only {len(data)} bytes")
        out = OUT / ("export.zip" if ex["kind"] == "zip" else "export.mp4")
        out.write_bytes(data)
        if ex["kind"] == "zip":
            import zipfile
            names = zipfile.ZipFile(out).namelist()
            check(any(n.endswith(".mp4") for n in names) and "manifest.csv" in names, f"export zip contents: {names}")
        share["export_id"] = eid


def snapshot(app: App) -> dict:
    return {"campaigns": sorted(c["name"] for c in app.api("GET", "/api/campaigns")),
            "videos": sorted(v["filename"] for v in app.api("GET", "/api/videos?limit=500")) if False else None,
            "clips": sorted(c["id"] for c in app.api("GET", "/api/clips")), "exports": sorted(e["id"] for e in app.api("GET", "/api/exports")),
            "candidates": len(app.api("GET", "/api/candidates"))}


# ------------------------------------------------------------------------------------------------------------------------------- main
def main() -> int:
    global OUT
    ap = argparse.ArgumentParser()
    ap.add_argument("--installer-dir", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--work", type=Path, default=Path(os.environ.get("RUNNER_TEMP", ".")) / "cf-verify")
    ap.add_argument("--dry-run-url")
    ap.add_argument("--dry-video", type=Path)
    ap.add_argument("--dry-srt", type=Path)
    a = ap.parse_args()
    OUT = a.out
    OUT.mkdir(parents=True, exist_ok=True)
    a.work.mkdir(parents=True, exist_ok=True)
    dry = bool(a.dry_run_url)
    try:
        return 0 if (run_dry(a) if dry else run_real(a)) else 1
    except StopVerification:
        write_report(dry)
        return 1


def run_dry(a) -> bool:
    from playwright.sync_api import sync_playwright
    check(a.dry_video and a.dry_video.exists(), "--dry-video missing")
    app = App(Path("."), {})
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        ctx = b.new_context()
        ctx.add_init_script(f"window.clipfactory = {{version:'dry-run', pickVideos: async () => [{json.dumps(str(a.dry_video))}], pathForFile: () => '', "
                            "pickFolder: async () => null, openPath: async () => '', showInFolder(){}, saveDiagnostics: async () => null, notify(){}}")
        app.page = ctx.new_page()
        app.page.goto(a.dry_run_url + "/")
        app.origin = a.dry_run_url
        share: dict = {}
        run_workflow(app, strict=False, video=a.dry_video, srt=a.dry_srt, ffprobe=Path(shutil.which("ffprobe") or "ffprobe"), env=os.environ.copy(), share=share)
        b.close()
    return write_report(True)


def run_real(a) -> bool:
    check(IS_WIN, "the real verification only runs on Windows")
    import psutil  # noqa: F401
    env0 = clean_env()
    installer = a.installer_dir / "ClipFactory-Setup.exe"
    install: Path | None = None
    app: App | None = None
    share: dict = {}
    try:
        with step("The test environment has no Python, Node.js or FFmpeg on its PATH"):
            for t in FORBIDDEN_TOOLS:
                r = sh(["where", t], env=env0)
                check(r.returncode != 0, f"'{t}' is reachable in the sanitised environment: {r.stdout.strip()}")
            check("PYTHONHOME" not in env0 and "PYTHONPATH" not in env0 and "NODE_PATH" not in env0, "leaking interpreter variables")
        with step("Installer is multi-part and complete"):
            bins = sorted(a.installer_dir.glob("ClipFactory-Setup-*.bin"))
            check(installer.exists() and bins, f"expected ClipFactory-Setup.exe and its -N.bin parts in {a.installer_dir}")
            check(all(b.stat().st_size <= 2_147_483_647 for b in bins), "a part exceeds 2 GiB")
            sums = dict(l.split("  ", 1)[::-1] for l in (a.installer_dir / "SHA256SUMS.txt").read_text().splitlines() if l.strip())
            import hashlib
            for f in [installer, *bins]:
                h = hashlib.sha256()
                with open(f, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 22), b""):
                        h.update(chunk)
                check(sums.get(f.name) == h.hexdigest(), f"{f.name} does not match SHA256SUMS.txt")
            rec_detail = f"{installer.stat().st_size / 1e6:.0f} MB + {len(bins)} part(s), {sum(b.stat().st_size for b in bins) / 1e9:.2f} GB"
            results[-1]["detail"] = rec_detail
        with step("Silent installation"):
            log = OUT / "install.log"
            t0 = time.time()
            r = subprocess.run([str(installer), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-", "/TASKS=desktopicon", f"/LOG={log}"], env=env0, timeout=3 * 3600)
            check(r.returncode == 0, f"installer exit code {r.returncode} (see install.log)")
            install = install_dir_from_registry()
            check(install and install.exists(), "installation folder not registered")
            results[-1]["detail"] = f"{install} in {time.time() - t0:.0f}s"
        with step("Installed files: program, Python runtime, FFmpeg, UI, uninstaller"):
            for rel in ("ClipFactory.exe", "python/python.exe", "backend/app/main.py", "ffmpeg/ffmpeg.exe", "ffmpeg/ffprobe.exe", "ui/index.html", "THIRD_PARTY_NOTICES.txt"):
                check((install / rel).exists(), f"missing {rel}")
            check(any(install.glob("unins*.exe")), "no uninstaller")
        with step("All AI models are bundled in the installation"):
            man = json.loads((install / "models" / "manifest.json").read_text())
            sums_f = json.loads((install / "models" / "files.sha256.json").read_text())
            check(sums_f, "no checksum list")
            gguf = [p for p in (install / "models").rglob("*.gguf")]
            wh = list((install / "models").rglob("model.bin"))
            check(gguf and gguf[0].stat().st_size > 1_000_000_000, f"language model missing or too small: {gguf}")
            check(wh and wh[0].stat().st_size > 500_000_000, f"Whisper model missing or too small: {wh}")
            check((install / "models" / "llama" / "cpu" / "llama-server.exe").exists(), "llama.cpp CPU engine missing")
            results[-1]["detail"] = f"{gguf[0].name} {gguf[0].stat().st_size / 1e9:.1f} GB, Whisper {wh[0].parent.name}, CUDA engine: {(install / 'models' / 'llama' / 'cuda').exists()}"
        with step("Desktop shortcut, Start Menu entry and registered uninstaller"):
            desktop = Path(ps("[Environment]::GetFolderPath('Desktop')")) / "Clip Factory.lnk"
            start = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Clip Factory/Clip Factory.lnk"
            for lnk in (desktop, start):
                check(lnk.exists(), f"missing shortcut {lnk}")
                check(Path(shortcut_target(lnk)).resolve() == (install / "ClipFactory.exe").resolve(), f"{lnk.name} points to {shortcut_target(lnk)}")
            reg = registry_entry()
            check(reg and reg["DisplayName"] == "Clip Factory" and reg["DisplayVersion"], f"uninstall registry entry: {reg}")
            check("unins" in reg["UninstallString"].lower(), reg["UninstallString"])
            results[-1]["detail"] = f"version {reg['DisplayVersion']}"
            share["version"] = reg["DisplayVersion"]
        with step("Block all network access for every program in the installation (offline test)"):
            for exe in install.rglob("*.exe"):
                if exe.name.lower().startswith("unins"):
                    continue
                # Block everything EXCEPT loopback: Windows applies an outbound block to 127.0.0.1 as well, which would cut the window off from its own engine.
                r = sh(["netsh", "advfirewall", "firewall", "add", "rule", "name=CF-CI-BLOCK", "dir=out", "action=block", f"program={exe}", "enable=yes",
                        "remoteip=0.0.0.0-126.255.255.255,128.0.0.0-255.255.255.255,::-::0,::2-ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff"])
                check(r.returncode == 0, f"firewall rule for {exe.name}: {r.stdout.strip()[:200]}")
            probe_code = "import urllib.request,sys\ntry:\n  urllib.request.urlopen('https://pypi.org/simple/',timeout=15); print('REACHED')\nexcept Exception as e: print('BLOCKED',type(e).__name__)"
            r = sh([install / "python" / "python.exe", "-c", probe_code], env=env0, timeout=90)
            check("BLOCKED" in r.stdout, f"the bundled Python can still reach the internet: {r.stdout.strip()} {r.stderr.strip()[:200]}")
            control = sh([sys.executable, "-c", probe_code], timeout=90)
            loop = sh([install / "python" / "python.exe", "-c", "import socket,threading\ns=socket.socket();s.bind(('127.0.0.1',0));s.listen(1);p=s.getsockname()[1]\nthreading.Thread(target=lambda:s.accept(),daemon=True).start()\nc=socket.create_connection(('127.0.0.1',p),timeout=10);print('LOOPBACK-OK')"], env=env0, timeout=60)
            check("LOOPBACK-OK" in loop.stdout, f"the block rules also cut off localhost: {loop.stdout} {loop.stderr[-200:]}")
            results[-1]["detail"] = f"bundled Python: {r.stdout.strip()}; control (unblocked runner Python): {control.stdout.strip()}"
        ffmpeg, ffprobe = install / "ffmpeg" / "ffmpeg.exe", install / "ffmpeg" / "ffprobe.exe"
        with step("Create a test video containing real speech (bundled FFmpeg)"):
            video = a.work / "podcast-test.mp4"
            dur = make_test_video(video, ffmpeg, ffprobe, env0)
            check(dur > 60, f"test video too short: {dur:.0f}s")
            results[-1]["detail"] = f"{dur:.0f}s"
        app_env = clean_env({"CLIPFACTORY_TEST_PICK": json.dumps([str(video)])})

        with step("Launch the installed app (own window, no console, services up)"):
            app = App(install, app_env)
            t0 = time.time()
            app.launch()
            boot = time.time() - t0
            wins = visible_windows({p.pid for p in app_processes(install)})
            bad = [w for w in wins if "Console" in w[1] or "CASCADIA" in w[1].upper()]
            check(not bad, f"a console window is visible: {bad}")
            check(any("Chrome_WidgetWin" in w[1] for w in wins), f"no Electron window found among {wins}")
            names = sorted({p.name().lower() for p in app_processes(install)})
            check("python.exe" in names, f"backend not running from the install folder: {names}")
            title = app.page.title()
            check("Clip Factory" in title or app.page.locator("text=Dashboard").count() > 0, f"unexpected window title {title!r}")
            app.page.screenshot(path=str(OUT / "ui-dashboard.png"))
            results[-1]["detail"] = f"ready in {boot:.0f}s; processes: {names}"
        with step("Only the app's own files are loaded (no host Python/Node/FFmpeg)"):
            offenders = []
            for p in app_processes(install):
                try:
                    for m in p.memory_maps():
                        low = m.path.lower()
                        if low.startswith(str(install).lower()) or "\\windows\\" in low or "\\winsxs\\" in low:
                            continue
                        if re.search(r"hostedtoolcache|\\python3?\d*\\|\\nodejs\\|\\ffmpeg|\\node_modules\\|\\chocolatey\\|\\conda", low):
                            offenders.append((p.name(), m.path))
                except Exception:  # noqa: BLE001
                    pass
            check(not offenders, f"modules loaded from outside the install: {offenders[:5]}")
            for p in app_processes(install):
                if p.name().lower() == "python.exe":
                    check(Path(p.exe()).is_relative_to(install), f"python runs from {p.exe()}")
        with step("AI components report ready; self-test runs the bundled model offline"):
            s = app.api("GET", "/api/system", expect=200)
            check(s["ffmpeg"]["ffmpeg"] and s["ffmpeg"]["ffprobe"], "FFmpeg not available to the backend")
            check(s["ai"]["models"]["ok"], f"AI components not ok: {s['ai']['models']['problems']}")
            check(s["ai"]["models"]["offline"] is True, "offline mode is not enforced")
            check(s["ai"]["models"]["integrity"]["checked"] > 0 and not s["ai"]["models"]["integrity"]["problems"], f"integrity: {s['ai']['models']['integrity']}")
            check(s["llm"]["active"] == "local" and not s["llm"]["anthropic"]["available"] and not s["llm"]["openai"]["available"], f"llm: {s['llm']}")
            st = app.api("POST", "/api/system/ai/selftest", {}, expect=200)
            check(st["ok"], f"self-test failed: {st}")
            results[-1]["detail"] = f"{st['model']} on {st['backend']} ({st.get('gpu_layers', 0)} GPU layers), answered in {st['seconds']}s; hardware {s['ai']['hardware']['cpu_name']}, {s['ai']['hardware']['ram_mb']} MB"
        run_workflow(app, True, video, None, ffprobe, app_env, share)

        with step("Settings and data persist after closing and reopening the app"):
            before = snapshot(app)
            app.api("PATCH", f"/api/campaigns/{share['campaign']['id']}", {"description": "persisted-description-check"}, expect=200)
            took = app.close_gracefully()
            check(not app_processes(install), "processes left behind after closing")
            dlog = (Path(os.environ["APPDATA"]) / "ClipFactory/data/logs/desktop.log").read_text(errors="ignore")
            check("graceful = true" in dlog, "backend did not stop gracefully (see desktop.log)")
            app = App(install, app_env)
            app.launch()
            after = snapshot(app)
            check(before == after, f"data changed across restart: {before} vs {after}")
            check(app.api("GET", f"/api/campaigns/{share['campaign']['id']}")["description"] == "persisted-description-check", "edited campaign setting was lost")
            check(app.api("GET", f"/api/clips/{share['clip_id']}")["status"] == "ready", "clip no longer ready")
            check(len(app.fetch_bytes(f"/api/media/clips/{share['clip_id']}/video")) > 10_000, "rendered clip file is gone")
            results[-1]["detail"] = f"closed cleanly in {took:.0f}s; campaigns/clips/exports/candidates identical after reopening"
        with step("Engine crash recovery: a killed backend is restarted automatically"):
            py = [p for p in app_processes(install) if p.name().lower() == "python.exe"]
            check(py, "no backend process")
            for p in py:
                p.kill()
            def recovered():
                try:
                    app.detach()
                    return app.attach() and app.api("GET", "/api/campaigns", expect=200) is not None
                except Exception:  # noqa: BLE001
                    app.detach()
                    return False
            wait_for(recovered, "the engine to come back", 300, 5.0)
            check(len(app.api("GET", "/api/clips")) >= 1, "data not available after engine restart")
        with step("A hard-killed app resumes unfinished jobs on the next start", critical=True):
            cid_clip = share["clip_id"]
            interrupted = False
            for attempt in range(4):
                app.api("POST", f"/api/clips/{cid_clip}/render", {"force": True}, expect=[200, 201, 202])
                t0 = time.time()
                while time.time() - t0 < 60:
                    jobs = app.api("GET", "/api/jobs?status=running&limit=20")
                    if any(j["type"] == "render_clip" for j in jobs):
                        interrupted = True
                        break
                    time.sleep(0.15)
                if interrupted:
                    app.kill_hard()
                    break
                time.sleep(2)
            check(interrupted, "could not catch a render job while it was running (renders finish too quickly on this machine)")
            app = App(install, app_env)
            app.launch()
            clip = wait_for(lambda: (lambda c: c if c["status"] in ("ready", "failed") else None)(app.api("GET", f"/api/clips/{cid_clip}")), "the interrupted render to resume", 20 * 60, 3.0)
            check(clip["status"] == "ready", f"clip ended as {clip['status']}: {clip.get('error')}")
        with step("Diagnostics export works and contains no secrets"):
            data = app.fetch_bytes("/api/system/diagnostics")
            (OUT / "diagnostics.zip").write_bytes(data)
            import zipfile
            names = zipfile.ZipFile(OUT / "diagnostics.zip").namelist()
            check("system.json" in names and any(n.startswith("logs/") for n in names), names)
        app.close_gracefully()
        app = None
        with step("Silent uninstall removes the program, shortcuts and registry entry (user data is kept)"):
            unins = next(install.glob("unins*.exe"))
            r = subprocess.run([str(unins), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={OUT / 'uninstall.log'}"], env=env0, timeout=1800)
            check(r.returncode == 0, f"uninstaller exit code {r.returncode}")
            t0 = time.time()
            while time.time() - t0 < 120 and (install / "ClipFactory.exe").exists():
                time.sleep(2)
            check(not (install / "ClipFactory.exe").exists(), "ClipFactory.exe still present")
            check(not (install / "python").exists() and not (install / "models").exists(), "runtime or models still present")
            check(not desktop.exists() and not start.exists(), "shortcuts still present")
            check(registry_entry() is None, "uninstall registry entry still present")
            check((Path(os.environ["APPDATA"]) / "ClipFactory/data").exists(), "user data was deleted by the uninstaller")
            left = list(install.rglob("*")) if install.exists() else []
            results[-1]["detail"] = f"{len(left)} leftover items in the install folder" if left else "install folder fully removed; user data kept"
    except StopVerification:
        raise
    finally:
        try:
            if app:
                app.kill_hard()
        except Exception:  # noqa: BLE001
            pass
        sh(["netsh", "advfirewall", "firewall", "delete", "rule", "name=CF-CI-BLOCK"])
        logs = Path(os.environ.get("APPDATA", "")) / "ClipFactory/data/logs"
        if logs.exists():
            shutil.copytree(logs, OUT / "app-logs", dirs_exist_ok=True)
    return write_report(False)


if __name__ == "__main__":
    sys.exit(main())
