# Cogniflex models

Research workspace where the Cogniflex detection models are explored, trained and evaluated. Nothing here runs in production: finished models are published on Hugging Face and served by the [inference service](../inference/README.md).

## Models

| Model | Architecture | Training data | Recorded result |
|---|---|---|---|
| [Litmus Text (en)](https://huggingface.co/cogniflex/litmus-text-en) v1.0 | DeBERTa-v3 base with a custom head | Text detector v2 mix, 148,960 texts | Benchmark core AUROC 0.998, TPR 98.4% at 1% FPR |
| [Litmus Text Lite (en)](https://huggingface.co/cogniflex/litmus-text-lite-en) v2.0 | RoBERTa base with a custom head | Text detector v2 mix, 148,960 texts | Benchmark core AUROC 0.998, TPR 97.1% at 1% FPR |
| [Litmus Text Lite (en)](https://huggingface.co/cogniflex/litmus-text-lite-en/tree/v1.0) v1.0 | RoBERTa base with a custom head | [AI vs Human Text](https://www.kaggle.com/datasets/shanegerami/ai-vs-human-text), every 5th row (97,447 texts) | F1 0.994 in-distribution, benchmark core AUROC 0.786 |
| [Sepia Image](https://huggingface.co/cogniflex/sepia-image) v1.0 | PE-Core ViT-B/16, whole image at 224x224 | Image detector v2 pool, about 142,000 images | Benchmark AUROC 0.959, TPR 83.6% at 5% FPR |
| [Sepia Image Lite](https://huggingface.co/cogniflex/sepia-image-lite) v1.0 | PE-Core ViT-S/16, whole image at 224x224 | Image detector v2 pool, about 142,000 images | Benchmark AUROC 0.938, TPR 77.1% at 5% FPR |
| [Sienna Image](https://huggingface.co/cogniflex/sienna-image) v2.0 | ResNet-18, whole image at 224x224 | Image detector v2 pool, about 142,000 images | Benchmark AUROC 0.888, TPR 58.3% at 5% FPR |
| [Sienna Image](https://huggingface.co/cogniflex/sienna-image/tree/v1.0) v1.0 | Two ResNet-18, for images with and without a face | [Tiny GenImage](https://www.kaggle.com/datasets/yangsangtai/tiny-genimage) (24,000 images) and [DeepDetect 2025](https://www.kaggle.com/datasets/ayushmandatta1/deepdetect-2025) (90,409 images) | 93.1% and 88.1% accuracy in-distribution, benchmark AUROC 0.588 |

The benchmark results come from the independent text and image benchmarks described below. Read the other numbers with care: they were measured on held-out parts of the same datasets, which were also used to decide when to stop training. Results on other sources, languages and newer AI generators were not measured and are likely much lower. The model cards on Hugging Face have the full training details.

There is no video model yet, only early experiments in `utils/video_utils/`.

## Structure

- `notebooks/` - data exploration and training
  - `texts_detection.ipynb` - text model
  - `general_model_images.ipynb` and `face_model_images.ipynb` - image models v1
  - `models_optimization.ipynb` - making the models smaller for production
- `utils/` - helpers for loading data, training and visualization
- `prod_utils/` - model code prepared for the inference service
- `workflow_model/` - script that checks a trained model
- `text_v2/` - English text detector v2: benchmark, OpenRouter generation, Kaggle training and evaluation
- `image_v2/` - image detector v2: benchmark, paired generations, Kaggle training and evaluation

## Text detector v2

Built and evaluated with the scripts in `text_v2/`. Heavy steps run as private Kaggle kernels (`text_v2/kaggle/*`, pushed with the `kaggle` CLI); local work files live outside the repo.

1. `kaggle/build_raid` and `kaggle/build_pool` filter the public corpora below into human pools and labelled extras
2. `make_jobs.py` + `generate.py` write AI counterparts of human documents through OpenRouter (`OPENROUTER_TOKEN`), from the same titles, so topic is not a cue
3. `make_bench.py` assembles the benchmark from documents never used for training
4. `kaggle/build_human2` adds pre-2022 human text, dropping any chunk that shares an 8-word sequence with the benchmark
5. `kaggle/train` fine-tunes the detector (`python push.py <run> CFX_BASE=<encoder>`) and scores the benchmark
6. `evaluate.py` reports the metrics; `static_scores/` scores the benchmark with the real backend rules, and `fusion.py` fits the backend score fusion from both
7. `cpu_latency.py` measures CPU latency through the production `TextDetector`

The full training report, results, lessons and next steps are in [docs/litmus-text-training.md](../docs/litmus-text-training.md).

Text is whitespace-flattened before tokenization, in training and in the inference service: the human corpora lost their paragraph breaks, so layout would otherwise be a strong false AI cue.

### Datasets

| Dataset | Use | License |
|---|---|---|
| [RAID](https://huggingface.co/datasets/liamdugan/raid) | human and AI text, 8 domains; only clean, paraphrase and synonym rows | MIT |
| [MAGE](https://huggingface.co/datasets/yaful/MAGE) | human and AI text, 10 domains (labels inverted in the source) | Apache-2.0 |
| [rasbt/human-vs-ai-50k](https://huggingface.co/datasets/rasbt/human-vs-ai-50k) | human and 2026-era AI text; Kimi rows dropped from training | mixed, per row |
| [AESLC](https://huggingface.co/datasets/Yale-LILY/aeslc), [ELI5](https://huggingface.co/datasets/sentence-transformers/eli5), [Amazon polarity](https://huggingface.co/datasets/fancyzhx/amazon_polarity) | human emails, answers, reviews and their titles as prompts | unknown, Apache-2.0 |
| [FineWeb](https://huggingface.co/datasets/HuggingFaceFW/fineweb) CC-MAIN-2019-04 / 2021-04, [CNN/DailyMail](https://huggingface.co/datasets/abisee/cnn_dailymail), [XSum](https://huggingface.co/datasets/EdinburghNLP/xsum), [PG-19](https://huggingface.co/datasets/emozilla/pg19), [Wikipedia](https://huggingface.co/datasets/wikimedia/wikipedia), [WritingPrompts](https://huggingface.co/datasets/euclaise/writingprompts), [arXiv abstracts 2021](https://huggingface.co/datasets/gfissore/arxiv-abstracts-2021), [arXiv](https://huggingface.co/datasets/ccdv/arxiv-summarization) / [PubMed](https://huggingface.co/datasets/ccdv/pubmed-summarization) summarization | extra pre-2022 human text | ODC-By, Apache-2.0, unknown, CC-BY-SA |
| OpenRouter generations | ~3.5k training and ~1.1k benchmark AI texts from 13 current models; 4 of them (Grok 4.3, Kimi K2.6, GPT-5.4 Mini, Claude Sonnet 5) only in the benchmark | generated |
| [TextSight 2026](https://huggingface.co/datasets/textsightai/ai-text-detection-benchmark-2026), [SemEval-2024 Task 8](https://huggingface.co/datasets/d0rj/SemEval2024-task8), [20 Newsgroups](https://huggingface.co/datasets/SetFit/20_newsgroups), [ASAP](https://huggingface.co/datasets/llm-aes/asap-7-original), MAGE OOD and the rasbt test split | benchmark only | per source |

## Image detector v2

Built and evaluated with the scripts in `image_v2/`. Heavy steps run as private Kaggle kernels, pushed with `image_v2/kaggle/push.py`; local work files live outside the repo. Steps, results and lessons are in [docs/sepia-image-training.md](../docs/sepia-image-training.md).

| Dataset | Use | License |
|---|---|---|
| [Frontier Synthetic Images 2026](https://huggingface.co/datasets/Thermostatic/frontier-synthetic-images-2026), [CommunityForensics](https://huggingface.co/datasets/OwensLab/CommunityForensics), [Midjourney v6](https://huggingface.co/datasets/brivangl/midjourney-v6-llava), [FLUX-Reason-6M](https://huggingface.co/datasets/LucasFang/FLUX-Reason-6M), [DALL-E 3](https://huggingface.co/datasets/OpenDatasets/dalle-3-dataset), [Nano Banana](https://huggingface.co/datasets/bitmind/nano-banana) | training, AI | Apache-2.0 and CDLA-Permissive-2.0 parts, CC BY 4.0, MIT, Apache-2.0, CC0, MIT |
| [CommonCatalog CC BY](https://huggingface.co/datasets/common-canvas/commoncatalog-cc-by), [Open Images](https://huggingface.co/datasets/finedet/openimages), [PD12M](https://huggingface.co/datasets/Spawning/PD12M), [Megalith CC0](https://huggingface.co/datasets/Spawning/megalith-cc0), [StockImages-CC0](https://huggingface.co/datasets/KoalaAI/StockImages-CC0), [Openclipart](https://huggingface.co/datasets/nyuuzyou/openclipart), [website screenshots](https://huggingface.co/datasets/ronantakizawa/webui) | training, real | CC BY, CC BY 4.0, CDLA-Permissive-2.0, CC0 images (MIT list), CC0, CC0, MIT |
| [OpenFake](https://huggingface.co/datasets/ComplexDataLab/OpenFake), [So-Fake-OOD](https://huggingface.co/datasets/saberzl/So-Fake-OOD), [CommunityForensics-Eval](https://huggingface.co/datasets/OwensLab/CommunityForensics-Eval), [WikiArt](https://huggingface.co/datasets/huggan/wikiart), [Unsplash Lite](https://huggingface.co/datasets/1aurent/unsplash-lite), [DOCCI](https://huggingface.co/datasets/google/docci) | benchmark only | per source, some non-commercial |
| OpenRouter and Codex generations | 281 benchmark images from 11 current models and Codex, written from descriptions of real photos | generated |

## Getting started

You need [uv](https://docs.astral.sh/uv/).

```bash
cd model
uv venv --python 3.12
uv pip install -r requirements.txt
```

Open a notebook in your editor and select `.venv` as its kernel. Download the datasets from the links above and change the paths in the notebook to where you saved them. Datasets and trained weights are not stored in Git.

## From training to production

1. Train and evaluate a model here and export its weights
2. Upload them to the model's repository on [Hugging Face](https://huggingface.co/cogniflex)
3. Add the code that runs the model to `inference/` and point it to the new revision

See [Updating a model](../inference/README.md#updating-a-model) for the last step.
