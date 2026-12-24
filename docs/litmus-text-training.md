# Litmus Text: training report and playbook

How the English text detectors `litmus-text-en` v1.0 and `litmus-text-lite-en` v2.0 were built: data,
benchmark, training, results, what went wrong and how to continue. Code is in `model/text_v2/`.
Work done in December 2026.

## Released artifacts

| Artifact | What | Pin |
|---|---|---|
| [cogniflex/litmus-text-en](https://huggingface.co/cogniflex/litmus-text-en) `v1.0` | DeBERTa-v3-base detector, used by the service | weights at `906c562` (pinned in `inference/weights/models.json`) |
| [cogniflex/litmus-text-lite-en](https://huggingface.co/cogniflex/litmus-text-lite-en) `v2.0` | RoBERTa-base detector, faster fallback | `ed4f02d` |
| `litmus-text-lite-en` `v1.0` | The original model (trained on one Kaggle dataset) | `a77e72c` (old tag `v1` = `3c6b2dc`) |
| [cogniflex/litmus-text-en-bench](https://huggingface.co/datasets/cogniflex/litmus-text-en-bench) | Public 80% of the benchmark + result tables | `v1.0` |
| [cogniflex/litmus-text-en-generations](https://huggingface.co/datasets/cogniflex/litmus-text-en-generations) | 4,382 OpenRouter generations | `v1.0` |
| Kaggle `duckysmacky/cfx-text-bench` (private) | Full benchmark including the private 20% | - |
| Kaggle `duckysmacky/cfx-fresh-train` (private) | Training generations | - |

Later commits on the model repos only change the card. Model weights are Apache-2.0.

**Naming.** Family `litmus`. `litmus-text-<lang>` is the main text model. `<lang>` is a language code or
`multi`. `-lite` means smaller and faster. `large`/`pro` is reserved for a future long-context base.
Versions are git tags (`vX.Y`) on the HF repo. The service pins a commit SHA, never a tag.

## Starting point

The original model scored core AUROC 0.786 on the new benchmark. At 0.5 it flagged 63% of human texts.
The backend fused it as 75% static rules + 25% model. Static rules on their own reach AUROC 0.815, but
their scores rarely pass 0.5, so the fused verdict caught only about 5% of AI text. Two separate problems:
a weak model and a fusion that hid it.

## Serving contract

Anything that trains a new text model for the existing inference code must keep this:

- The encoder attribute is named `roberta` (also for DeBERTa), and the head is
  `Dropout -> Linear(hidden, 256) -> ReLU -> Dropout -> Linear(256, 2)` on the first token. Class 1 = AI.
- `inference/.../detectors/text.py` builds the encoder with `AutoModel.from_config(AutoConfig.from_pretrained(dir))`,
  so any HF encoder works without code changes if `config.json`, `tokenizer.json` and `model.safetensors` are present.
- Input is whitespace-flattened (`" ".join(text.split())`) and truncated to 512 tokens.
- Calibration: the temperature is folded into the last linear layer (weight and bias divided by T), so the
  softmax output is already calibrated.
- Weights are exported as fp16 safetensors. They load into an fp32 model; the max score difference vs fp32 is 0.0014.
- The backend sends only English (or undetected-language) text to the model (`AnalysisOrchestrator.shouldRunDynamicAnalysis`).
- The backend fusion weights (`app.analysis.fusion.text` in `backend/src/main/resources/application.yml`) are fitted
  **for one specific model**. Any new model needs a new fusion fit (see below).

## Data

### Human text

All of it is from before 2022, or from curated human splits, so it can't contain LLM output.

| Source | Role |
|---|---|
| RAID human split (8 domains) | train + benchmark core |
| AESLC emails, ELI5 answers, Amazon polarity reviews | train + benchmark core (their titles also prompt the generations) |
| MAGE human, rasbt/human-vs-ai-50k human | train |
| FineWeb CC-MAIN-2019-04 / 2021-04, CNN/DailyMail, arXiv, PG-19, Wikipedia, WritingPrompts | extra human text ("human2"), 8-gram deduplicated against the benchmark |
| XSum, PubMed, arXiv summarization | added in the v4 recipe, did not help |
| 20 Newsgroups, ASAP essays, SemEval, MAGE OOD, rasbt test, TextSight | benchmark only |

### AI text

- **RAID**, only the `none`, `paraphrase` and `synonym` attacks. The noise attacks (typos, homoglyphs,
  whitespace) exist only on AI rows and teach "noisy text = AI". Only a third of the base (non-chat) model rows
  are kept, because they're mostly degenerate.
- **MAGE.** Its labels are inverted in the source.
- **rasbt/human-vs-ai-50k**, with Kimi rows removed because Kimi is a held-out benchmark generator.
- **Fresh generations** (`make_jobs.py`, `generate.py`, `prompts.py`): written from the titles of real human
  documents through OpenRouter, each title used once.
  - **Training generators:** deepseek/deepseek-v4-flash, google/gemma-4-31b-it, openai/gpt-6-luna, qwen/qwen3.8-flash,
    mistralai/mistral-small-2603, anthropic/claude-haiku-5.5, google/gemini-3.1-flash-lite, z-ai/glm-5.3-flash,
    minimax/minimax-m3.1-flash.
  - **Held-out, benchmark only:** x-ai/grok-4.3 and moonshotai/kimi-k2.6 (vendors never seen in training),
    openai/gpt-5.4-mini and anthropic/claude-sonnet-5 (larger models of seen vendors).
  - **Prompts:** 15 genre templates with a target length. 45% of jobs add a "sound like a real person", casual or
    first-person instruction. Light-edit jobs ask a model to polish a human text.
  - **Cleaning:** `strip_markdown` and `clean_generation` remove bold, headings, bullets, `---`, "Sure, here is..."
    preambles and trailers. Without that, formatting alone gives the label away.
  - **Cost:** about $1.36 of a $2 key for about 4,600 texts (benchmark $0.70, train $0.66). About $0.64 is left.

### OpenRouter quirks

- Turn reasoning off per call (`reasoning: {"enabled": false}`). GLM and MiniMax refuse that and need
  `{"effort": "low"}`, which can't be combined with `max_tokens`.
- Mistral Large and Cohere used up the whole token budget on reasoning, so they were dropped. Sonnet 5.5/5.6
  can't turn reasoning off, so Sonnet 5 was used.
- `usage: {"include": true}` returns the cost per call. `generate.py` tracks the budget and can resume from its JSONL output.
- About 0.5% of outputs are refusals ("I can't write a review pretending..."). Filter them in any public release.

## Benchmark

Built by `make_bench.py`. It has 11,576 rows; the slices are described in the dataset card. Design rules:

- **Topic matching.** Each core AI text is written from the title of a core human document and shares its
  `doc_id`, so topic and genre can't predict the label.
- **Split by document.** `md5(doc_id)` bucket: below 0.8 train, 0.8-0.85 validation, 0.85 and above benchmark.
  The extra human text is also 8-gram deduplicated against the benchmark.
- **Held-out generators** measure generalization to unseen vendors and larger models.
- **Separate stress slices:** light edits, pre-2022 human controls, older RAID generators, external sets.
- **Public/private.** A row is private when `int(md5(doc_id or row_id), 16) % 5 == 0` (2,324 rows). They're only
  in the private Kaggle dataset and `~/cfx-work/bench/bench_private.parquet`. The public 80% gives nearly the same
  numbers (core AUROC 0.999 vs 0.998 for litmus-text-en).

**Metrics** (`metrics.py`): AUROC, TPR at 1% and 5% FPR, FPR/TPR at 0.5, ECE, Brier. Look at TPR at a fixed low
FPR and at per-source FPR, not only AUROC: every run here had AUROC above 0.98, and the differences were all in
the tails. "Overall" in earlier reports means all rows except the edit slice.

## Training

`kaggle/train/train.py` runs as a Kaggle kernel on 2x T4 (pushed with `push.py`):

- encoder + head as above, max length 512, batch 32, lr 2e-5, 2 epochs, warmup 6%, weight decay 0.01, fp16 autocast with GradScaler, DataParallel, seed 13
- random crop to 40-320 words with p=0.5, so short inputs work; texts under 20 words dropped; exact duplicates dropped
- fresh generations repeated 3 times
- best checkpoint by validation AUROC (checked every 1,500 steps), then a temperature fit on validation, folded into the head
- writes the model, validation scores and benchmark scores, so a run is evaluated as soon as it finishes

DeBERTa-v3 checkpoints load as fp16 in transformers 5.x. Load them with `dtype=torch.float32`, otherwise
GradScaler fails with "Attempting to unscale FP16 gradients".

### Sampling recipes

| Recipe (commit) | Sampling | Loss |
|---|---|---|
| v2 (`cc438d6`) | classes balanced globally, each human source capped at 15,000, `CFX_TRAIN_SIZE` total | plain CE |
| v3 (`d248537`) | labels balanced **within each source** (RAID per domain), at most 15,000 per class; single-label sources capped at 4,000 | class-weighted CE |
| v4 (`fd8e014`) | v3 + XSum, PubMed, arXiv summarization; single-label cap 6,000 | class-weighted CE |
| v5 (`5b6a3e1`, current) | v4, but fresh generations join the stratum of the human document that prompted them, AI never outnumbers humans within a stratum, and fresh AI fills the AI budget first | class-weighted CE |

**`litmus-text-en` v1.0 is the v2 recipe** (148,960 rows, about 3.1 h, val AUROC 0.996, T=1.997).
**`litmus-text-lite-en` v2.0 is the v3 recipe** (123,139 rows, val AUROC 0.992, T=1.934).
No DeBERTa run used the v5 recipe yet.

## Experiment log

Benchmark numbers are from the full benchmark. "At 2% FPR" uses the threshold that gives 2% FPR on core human text.

| Run | Change | All AUROC | Core TPR@1% | Held-out TPR@1% | Control FPR | SemEval FPR | MAGE FPR | Edit TPR |
|---|---|---|---|---|---|---|---|---|
| original v1 | - | 0.827 | 0.086 | 0.093 | - | - | - | - |
| smoke | 4k rows | 0.955 | 0.700 | 0.639 | 0.094 | 0.154 | 0.042 | 0.507 |
| roberta-v1 | first full run, 120k | 0.984 | 0.981 | 0.979 | **0.380** | 0.336 | 0.324 | 0.711 |
| roberta-v2 | v2 recipe (flatten, attack filter, human2) | 0.984 | 0.953 | 0.944 | 0.005 | 0.235 | 0.127 | 0.352 |
| roberta-v3 | v3 recipe | 0.985 | 0.971 | 0.953 | 0.009 | 0.154 | 0.144 | 0.366 |
| roberta-v4 | v4 recipe | 0.984 | 0.951 | 0.939 | 0.009 | 0.228 | 0.175 | 0.303 |
| roberta-v5 | v5 recipe | 0.982 | 0.967 | 0.953 | 0.010 | 0.235 | 0.186 | 0.324 |
| **deberta-v2** | v2 recipe, DeBERTa-v3-base | **0.987** | **0.984** | 0.972 | 0.011 | **0.114** | 0.138 | 0.345 |
| deberta-v4 | v4 recipe | 0.985 | 0.984 | **0.977** | 0.024 | 0.188 | 0.146 | 0.408 |

The last four columns are rates at 2% core FPR. Control, SemEval and MAGE are false positives on human text;
Edit is the share of light edits caught. deberta-v1 crashed on the fp16 checkpoint issue.

What each step taught:

1. **roberta-v1 looked perfect and wasn't.** Core 0.999, but it flagged 38% of the pre-2022 controls, 86% of
   Usenet posts at 0.5. The human corpora had lost their line breaks, so "has paragraphs" meant "AI".
   Flattening only at test time already cut Usenet FPR from 0.86 to 0.21. Retraining flattened fixed it.
2. **roberta-v2 fixed layout and exposed corpus style.** RAID news human FPR was 54%: once humans were capped
   per source, RAID and MAGE became AI-heavy, so "looks like RAID" meant "AI". Balancing within sources (v3) fixed it.
3. **More formal human text (v4) didn't help.** Fresh generations reuse RAID, AESLC, ELI5 and Amazon titles,
   so they added AI-only rows in exactly those styles. v5 puts them in the same stratum as their source.
   It fixed the mechanism but didn't beat v3 on RoBERTa.
4. **The base model mattered more than recipe tweaks.** DeBERTa on the older v2 recipe beat every RoBERTa
   recipe, with lower student-essay FPR (11% vs 15% for roberta-v3).
5. An ensemble with the best public detector (tropa) didn't clearly help.

## Final results

Full benchmark, raw model scores. Complete per-slice tables are in the bench dataset's `results/`, and the
reproducible CSV comes from `evaluate.py --out`.

| | litmus-text-en v1.0 | lite v2.0 | lite v1.0 | tropa (best public) | fakespot |
|---|---|---|---|---|---|
| Core AUROC | 0.998 | 0.998 | 0.786 | 0.984 | 0.941 |
| Core TPR @1% FPR | 0.984 | 0.971 | 0.086 | 0.781 | 0.683 |
| Held-out generators TPR @1% FPR | 0.972 | 0.953 | 0.093 | 0.760 | 0.643 |
| Edit TPR @0.5 | 0.599 | 0.655 | 0.915* | 0.528 | 0.444 |
| MAGE OOD AUROC | 0.897 | 0.886 | 0.781 | 0.923 | 0.928 |
| CPU p50 / p95, 2 threads | 533 / 902 ms | 332 / 618 ms | - | - | - |
| fp16 size | 368 MB | 250 MB | 250 MB | - | - |

\* v1 flags almost everything, including 63% of human text.

Other public detectors tested: desklib 0.924, superannotate 0.926, rasbt 0.888, fastdetect 0.784, binoculars 0.718,
hello_simpleai 0.680 (core AUROC). Accuracy holds across lengths (AUROC 0.985 under 50 words, 0.998 over 400).

**The raw 0.5 threshold is too eager**: it flags 12% of core human text. Use a stricter threshold or the fusion.

### Service fusion

`fusion.py` fits a logistic regression on `[logit(p_model), static_score]` over the core slice with grouped
5-fold CV by `doc_id` and `class_weight="balanced"`. Per-rule indicators added nothing on top of the static score
with a strong model, so `rule-weights` is empty. Fit for litmus-text-en v1.0: intercept -5.46, model logit 2.08,
static 1.26. In CV it gives AUROC 0.998, FPR 2.0% / TPR 98.7% at 0.5 and ECE 0.016. That is roughly equivalent to
a raw model threshold of about 0.92.

At that operating point:
- core human FPR 2.5%, pre-2022 controls 1.4%
- SemEval student essays 14%, MAGE human 16%
- light edits caught 35%, RAID-old AI 94.5%

### Fusion check and refit

The fusion weights belong to one model **and** one version of the static rules, so they go stale when
either changes. Run the check:

- whenever a new text model is trained or pinned in `models.json`
- after any change to the static rules or their config (`static-analysis-config.yml`, rule code, preprocessing)
- now and then (e.g. per release) with a refreshed benchmark, to catch drift from newer AI generators

Steps (commands in [Reproducing](#reproducing)):

1. Score the benchmark with the model (`bench_scores.parquet` from the training kernel, or any parquet with `row_id` + `p_ai`).
2. Score it with the **current** backend rules: `static_scores/score_static.py`. Never reuse an old
   `static_scores.parquet` after the rules changed.
3. Run `fusion.py --current <intercept>,<logit>,<static>` with the values from `application.yml`
   (defaults to the shipped ones). It prints out-of-fold metrics for "current weights" next to a fresh
   "learned" fit, and writes the refit to `--out`.
4. Decide:
   - If the current weights are within about 0.5 points of the refit on FPR and TPR at 0.5, and ECE stays
     under about 0.03, keep them.
   - Otherwise copy the refit into `application.yml` defaults, `.env.example` and the `backend/README.md`
     table, and run the backend tests (some tests use their own fixed weights and don't need changes).
5. Also look at the per-slice flag rates at the new operating point (control human, SemEval, MAGE, edits).
   The fit only sees the core slice, so a refit can trade core accuracy for worse behavior elsewhere.

`learned (+rules)` adds one indicator per static rule. It has never beaten the plain fit, but check it again
when rules are added; if it wins clearly, its rule coefficients go to `rule-weights` (quote keys as
`"[T8_EM_DASH_DENSITY]"`).

### Known weaknesses

- **Student essays** (SemEval/OUTFOX, ASAP-style) and **MAGE OOD human text**: formulaic, polished human writing.
- **Light AI edits** of human text: only about a third are caught, and it's arguable whether they should be.
- **The first 512 tokens only**, so the AI part of a mixed document can be missed (COGNIFLEX-45 tracks windowed scoring).
- **English only.**

## Reproducing

Local work dir: `~/cfx-work/` (venv with pandas, sklearn, CPU torch, transformers). It holds `gen/`, `pool/`,
`raid/`, `bench/`, `static/` and `runs/<name>/`, plus the `ship/` export dirs. Heavy steps run on Kaggle with GPU:
2 sessions at most at a time, 2x T4, 31 GB RAM, internet on.

```bash
cd model/text_v2

# data (Kaggle kernels, then local)
kaggle kernels push -p kaggle/build_raid      # RAID filter
kaggle kernels push -p kaggle/build_pool      # human pools, train extras, external bench sets
kaggle kernels push -p kaggle/build_human2    # extra pre-2022 human text, deduplicated against the bench
python make_jobs.py --pool <pool dir> --out-dir gen/          # train, bench and edit jobs
python generate.py --jobs gen/bench_jobs.jsonl --out gen/bench_gen.jsonl --budget 0.5   # OPENROUTER_TOKEN, resumable
python make_bench.py --pool-dir ... --raid-dir ... --fresh bench_gen.jsonl --out bench.parquet

# baselines and training
kaggle kernels push -p kaggle/baselines
python kaggle/train/push.py deberta-v6 CFX_BASE=microsoft/deberta-v3-base CFX_EPOCHS=2   # FRESH=0 / HUMAN2=0 to detach inputs
kaggle kernels output duckysmacky/cfx-train-deberta-v6 -p ~/cfx-work/runs/deberta-v6

# evaluation
python evaluate.py --bench bench.parquet --scores runs/<run>/bench_scores.parquet runs/baselines/scores.parquet [--full] [--out report.csv]

# fusion fit (static scores from the real backend rules)
cd ../../backend && ./gradlew -I ../model/text_v2/static_scores/classpath.gradle benchClasspath -PclasspathOut=/tmp/cp.txt
cd ../model/text_v2/static_scores && python score_static.py --bench bench.parquet --classpath /tmp/cp.txt --out static_scores.parquet
cd .. && python fusion.py --bench bench.parquet --static static_scores/static_scores.parquet --scores runs/<run>/bench_scores.parquet --out fusion.json

# CPU latency through the production TextDetector
python cpu_latency.py --model-dir runs/<run>/model --bench bench.parquet --threads 2
```

**Shipping:**
1. Export fp16 safetensors with config and tokenizer.
2. Upload to the HF repo and tag the version.
3. Write the card from the evaluate CSV.
4. Set the commit SHA in `inference/weights/models.json`.
5. Refit the fusion and update `application.yml`, `.env.example` and the `backend/README.md` table.
6. Update the model tables in `model/README.md`, `inference/README.md` and the root `README.md`.
7. Start the inference server with the downloaded weights and send test texts.

## Next steps

Highest value first:

1. **DeBERTa on the v5 recipe.** It has never been run, and the base model was the biggest single win. Compare
   SemEval/MAGE FPR and RAID news FPR against deberta-v2.
2. **Hard human negatives:** more student essays and formulaic human writing (ASAP, Persuade, IELTS-style essays,
   older news), kept out of the benchmark sources. This attacks the main false-positive slice.
3. **Light-edit training data:** the remaining $0.64 buys roughly 1,500 edits. Decide first whether edits should
   count as AI in the product; the benchmark currently labels them AI.
4. **Windowed scoring** for long texts (COGNIFLEX-45): 512-token windows with stride about 384 and a capped number
   of windows; return max and length-weighted mean. No retraining, but refit the fusion afterwards.
5. **Larger or long-context models:** deberta-v3-large is a likely accuracy gain at about 3x CPU cost. ModernBERT
   (8k context) would be the `large`/`pro` line; CPU cost grows quickly with length, so windows stay the default.

### Multilingual (`litmus-text-multi` or `-ru`, `-de`)

- The current models are English-only (English vocabulary and pretraining). Use a multilingual base:
  mDeBERTa-v3-base or XLM-RoBERTa-base (about 280M parameters, about 550 MB fp16, mostly embeddings).
- Recommended: keep the English model, train one multilingual model with English mixed in, route by the
  locale the backend already detects, and measure it on the English benchmark. Merge into one model only if
  English doesn't drop.
- Build a benchmark per language with the same design: pre-2022 native human text (not translated), fresh
  generations from native titles, held-out generators, light edits, a pre-2022 control set. Also check machine
  translation: translated human text can look like AI.
- Rerun the shortcut audit per language (layout, encoding, corpus style per source) before trusting any number.
- The static rules are tuned for English, so fit the fusion per language. The backend currently skips the model
  for non-English text; routing needs a small change in `AnalysisOrchestrator`.

### Shortcut audit checklist

Run this on every new data mix before believing the results:
- Compare FPR per human source and TPR per AI source at a fixed threshold. One source standing out means a corpus cue.
- Look at formatting: line breaks, markdown, unicode and whitespace, length distribution per label.
- Look at attack and noise columns: are they present on one label only?
- Is any source single-label? Then corpus style can stand in for the label.
- Check pre-LLM human controls from a different source than training (Usenet and essays caught both shortcuts here).
