# Benchmarking moment detection (Romanian)

**Status: not run yet.** The bundled model (`gemma-3-4b-it`, Q4_K_M) is a *provisional* default chosen on size, licence and multilingual reputation — **not**
on measured results. The benchmark here is how to replace that guess with numbers. Nothing in the installer claims a quality level before this has been run.

## What it measures
For each transcript the benchmark runs the same analysis pipeline as the app with every model you list (with and without the second-pass re-ranking) and, optionally, Claude/OpenAI as a reference.
* **Against your labels** (`<name>.labels.json`, the moments you would really clip): recall, precision and boundary overlap (IoU). This is the only measure of *quality*.
* **Against the reference** (no labels needed): how often the local model picks the same moments as Claude/OpenAI. This is *agreement*, not quality.
* Score spread (does it use the whole range or give everything 80?), invalid JSON / failures, seconds per hour of audio, and the effect of the second pass.

## How to run it
1. Put 8–15 Romanian episode transcripts in `tools/benchmark/data/` (`.srt`, `.vtt` or Whisper `.json`) — only material you may use. Add a `.labels.json` next to each with the moments you would cut
   (see `tools/benchmark/data/README.md`). More labelled moments = more trustworthy numbers.
2. (Optional) add repository secrets `ANTHROPIC_API_KEY` and/or `OPENAI_API_KEY` to compare with the cloud models. The desktop app never uses them.
3. Actions → **Benchmark moment detection** → Run workflow. Models to compare default to `gemma-3-4b-it,qwen2.5-7b-instruct`.
   `qwen2.5-3b-instruct` is research/non-commercial licensed; it is only allowed for benchmarking and the build refuses to ship it.
4. Download **benchmark-report** (`report.md`, `report.json`). Pick the model with the best recall/precision at an acceptable speed, then set `llm.default` and `llm.bundle` in `models/manifest.json`.

CPU-only runners are slow; a 7B model on a 30-minute transcript can take tens of minutes. `max_minutes` stops a model that is too slow — a model that cannot finish is also a result.

## Reading the results honestly
* Fewer than 5 transcripts or no labels → the report says so and its numbers are indicative only.
* Larger models usually select moments better but run slower; the benchmark reports seconds per transcript on the CI machine (CPU only), which is a *worst case* — PCs with an NVIDIA GPU are faster.
  Judge speed on the hardware your users actually have.
* The installer can bundle several models, but the app uses one; choose by measured results.
