# Getting ClipFactory-Setup.exe: GitHub step by step

You do not need to install anything on your own computer. GitHub builds the installer on its Windows machines, installs it on a second fresh
machine, runs a complete clipping workflow on the *installed* app, and only then hands you the installer.

## 1. Create the repository

1. Sign in at <https://github.com> (create a free account if you do not have one).
2. Click **+ → New repository**. Name it `clip-factory`.
3. Choose **Public**. This matters: the installer is expected to be several GB and a free account's *private* repositories only get 500 MB of
   artifact storage, so the build's upload would be refused. (The repository contains no secrets: no API keys are used anywhere. If you need
   it private you need a plan with more Actions storage.)
4. Leave "Add a README" **unticked** (the project already has one). Click **Create repository**.

## 2. Push the code

Unzip `clip-factory.zip`, open a terminal in the unzipped `clip-factory` folder (Windows: right-click → *Open in Terminal*), then:

```bash
git init -b main
git add .
git commit -m "Clip Factory desktop app"
git remote add origin https://github.com/<your-user>/clip-factory.git
git push -u origin main
```

If Git asks you to sign in, use your GitHub username and a *personal access token* as the password
(GitHub → Settings → Developer settings → Personal access tokens → "Tokens (classic)" → tick `repo` and `workflow`), or install GitHub Desktop and drag the folder in.

## 3. Run the build

1. In the repository open the **Actions** tab. If GitHub asks, click *"I understand my workflows, go ahead and enable them"*.
2. Click **Build and verify Windows installer** (left list) → **Run workflow** → leave the defaults → **Run workflow**.
3. Wait. This is a long run (it downloads several GB of models, builds, then installs and tests the result on a second machine) — plan for **hours, not minutes**; it has not been timed yet.
   You can close the page; GitHub emails you if it fails.

The workflow has four jobs. All must be green:

| Job | What it does |
|---|---|
| Unit tests (Linux) | backend, desktop shell and UI type-check/build |
| Build installer (Windows) | checks every download URL first, assembles Python/FFmpeg/models/Electron, compiles the multi-part installer |
| Install and test on a fresh Windows runner | silent install → launch → offline → full clipping workflow → close/reopen → crash recovery → uninstall |
| Publish verified installer | only runs if the two jobs before it passed; re-checks every checksum and the verdict file |

## 4. Download the installer

1. When the run is green, open it and scroll to **Artifacts**.
2. Download **ClipFactory-Setup-VERIFIED** (a zip, several GB). **Only this artifact is verified.** `ClipFactory-Setup-UNVERIFIED` exists while a run is
   in progress or after a failure; do not distribute it.
3. Unzip it. You get `ClipFactory-Setup.exe`, `ClipFactory-Setup-1.bin`, `-2.bin`, … , `SHA256SUMS.txt` and `verification.md`.
4. **Keep every file in the same folder** and double-click `ClipFactory-Setup.exe`. (The `.bin` files are parts of the same installer — it is split
   because a single Windows installer file cannot exceed ~2 GB per part.)

`verification.md` lists every check that passed on the real installed app, with timings.

### Giving the installer to other people (recommended): make a release

Artifacts expire (30 days). For something you can share permanently, push a version tag — the workflow then attaches the verified files to a GitHub Release:

```bash
git tag v1.1.0 && git push origin v1.1.0
```

Each part is under GitHub's 2 GiB per-file release limit.

## If something fails

* Open the failed job and read the red step. The **verification-report** artifact (`verification.md`, `app-logs/`, `install.log`, screenshots) is uploaded even when the test fails.
* *Pre-flight failed*: a download moved (e.g. the llama.cpp release renamed a file). The message names it; fix `models/manifest.json` or `packaging/fetch_assets.py`.
* Re-run just the failed jobs with **Re-run failed jobs**.

## What Windows will say when you first run it

The installer is **not code-signed** (signing needs a paid certificate), so Windows SmartScreen may show "Windows protected your PC" →
click **More info → Run anyway**. Antivirus software sometimes needs a moment to scan a 7 GB installer. To remove the warning, buy a code-signing certificate and sign
`ClipFactory-Setup.exe`, the update installer and `ClipFactory.exe` in `packaging/build_windows.py`; the rest of the pipeline does not change.

## Automatic updates

Update installers (`ClipFactory-Update-X.Y.Z.exe`, much smaller than the full installer because they leave out the AI models) and `latest.json` are produced by every build. To switch updates on:

1. Publish a release (above) so the files have stable URLs.
2. Set `clipFactory.updateFeed` in `desktop/package.json` to the URL of the release's `latest.json`
   (e.g. `https://github.com/<user>/clip-factory/releases/latest/download/latest.json`) **and** build the next version with that URL baked in.
3. Raise the version in `desktop/package.json` for each release.

Installed apps check about 30 s after start (the menu has *Help → Check for updates*), ask before downloading, verify size and SHA-256, and install silently, keeping your data.
Updates that change the AI models are announced as "needs the full installer".
