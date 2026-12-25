# Litmus Image: training report and playbook

How the image detector `litmus-image` v2.0 was built: data, benchmark, training, results, what went wrong and
how to continue. Code is in `model/image_v2/`. Work done in December 2026.

## Released artifacts

| Artifact | What | Pin |
|---|---|---|
| [cogniflex/litmus-image](https://huggingface.co/cogniflex/litmus-image) `v2.0` | PE-Core ViT-B/16 detector, used by the service | set in `inference/weights/models.json` |
| `litmus-image` `v1.0` | The original pair of ResNet-18 models | `4632dbe` (old tag `v1` = `81e0351`) |
| Kaggle `duckysmacky/cfx-img-bench-*` (private) | Benchmark: `core`, `wild`, `sofake`, `misc` kernels and the `fresh` dataset | - |
| Kaggle `duckysmacky/cfx-img-train-*`, `cfx-img-render-*` (private) | Training pool and its pre-rendered variants | - |

Model weights are Apache-2.0. The benchmark is not published: several of its sources are non-commercial or
have unclear image rights.

## Starting point

v1 was two ResNet-18 models, one for pictures where OpenCV found a face and one for the rest, trained on
Tiny GenImage and DeepDetect 2025. Its recorded accuracy was 93.1% and 88.1% on parts of the same datasets.
On the new benchmark it is close to guessing: AUROC 0.588, and 0.624 on the untouched files.

## Serving contract

Anything that trains a new image model for the existing inference code must keep this:

- `model.safetensors` (fp16, loaded as fp32) holds a `timm` model with one output, the logit for "AI".
- `config.json` has `architecture` (a timm name), `image_size`, `mean`, `std`, `logit_scale` and `logit_bias`.
  `P(AI) = sigmoid(logit * logit_scale + logit_bias)`.
- Preprocessing in `inference/.../detectors/photo.py`: apply the EXIF rotation, put transparency on white, resize the
  **whole image** to a square with PIL bicubic, normalize. The aspect ratio is not kept.
- The service answers `ai` from `P(AI) >= 0.5`, and the backend uses that directly: images have no static rules and
  no fusion. The operating point is therefore set by `logit_bias` alone.

## Benchmark

Built by `kaggle/build_bench` and `fresh.py`. No image is used for training: training images within a dhash distance
of 4 from any benchmark image are dropped.

| Slice | Real | AI | What |
|---|---|---|---|
| core | 2,998 (DOCCI, ImageNet) | 4,868 (OpenFake) | 18 generators that training leaves out |
| wild | 1,979 | 1,964 | Reddit images from OpenFake |
| social | 1,995 (Reddit, Tumblr, Bluesky) | 2,250 | So-Fake-OOD |
| fresh | 281 (Unsplash, DOCCI) | 281 | AI images generated from descriptions of the real ones, 11 current models plus Codex image generation |
| control | 1,987 | - | Unsplash, WikiArt, website screenshots; only for false positives |
| extra | - | 1,640 | older generators and tampered images; not in the headline |

The headline is core + wild + social + fresh, 16,616 images. A row is private when its md5 bucket says so (20%).

**Views.** File properties alone (size, format, bytes per pixel) separate the classes with AUROC 0.994, because each
source has its own export settings. The `norm` view sends both classes through one distribution of aspect ratio,
size and JPEG quality, which brings that down to 0.617. All headline numbers use `norm`. The other views (`jpeg75`,
`jpeg50`, `half`, `crop`, `screenshot`, `web`) start from it and test robustness.

**Metrics** (`evaluate.py`): AUROC, TPR at 1% and 5% FPR, FPR and TPR at 0.5, per slice and per real source.

## Training data

Only permissive sources (CC0, CC BY, public domain, Apache-2.0, MIT, CDLA-Permissive). Non-commercial and unclear sets are
evaluation only. Revisions are pinned in `kaggle/build_train/build_train.py`.

| Part | Source | Class |
|---|---|---|
| ai-frontier (27,290) | Thermostatic/frontier-synthetic-images-2026 without the held-out generators | AI |
| ai-other (26,996) | CommunityForensics (systematic), Midjourney v6, FLUX-Reason-6M, DALL-E 3, Nano Banana | AI |
| real-photo (28,000) | CommonCatalog CC BY | real |
| real-mixed | Open Images, PD12M museum archives, website screenshots | real |
| real-modern (20,160) | Megalith CC0, camera dates 2015-2022 | real |
| real-diverse (18,461) | CC0 stock photos, Wikimedia Commons, iNaturalist | real |
| real-art (4,590) | Openclipart CC0 drawings from before 2022 | real |

`kaggle/render_train` writes three augmented variants of each image on CPU: random crop, resize, light blur and one
or two JPEG or WebP re-encodes, the same for both classes. 4% of the images are validation.

## Training

`kaggle/train/train.py` trains one model per T4:

- pretrained timm backbone, one output, whole image squashed to a square
- AdamW, layer-wise learning rate decay 0.8, weight decay 0.05, batch 64, seed 13
- 100,000 images per epoch, classes balanced; inside a class, sources are weighted by size^0.25
- color changes (brightness, contrast, saturation) of strength 0.4
- scale and bias fitted on validation, then refitted with `calibrate.py` on the public benchmark part

## Experiment log

All 16,616 headline images, `norm` view, AUROC unless noted. FPR and TPR at 0.5 before the final calibration.

| Run | Change | AUROC | TPR@1% | TPR@5% | FPR | TPR | Fresh |
|---|---|---|---|---|---|---|---|
| litmus-image v1 | - | 0.588 | 0.033 | 0.106 | 0.169 | 0.263 | 0.565 |
| resnet18* | v1 architecture on the new data | 0.864 | 0.246 | 0.519 | 0.290 | 0.850 | 0.714 |
| convnext_t | ConvNeXt-T 384 | 0.916 | 0.389 | 0.692 | - | - | 0.749 |
| pe_crop | PE-Core-S 384, native-resolution crops | 0.938 | 0.585 | 0.769 | - | - | 0.764 |
| pe_squash | PE-Core-S 384, whole image | 0.938 | 0.509 | 0.774 | 0.198 | 0.909 | 0.800 |
| pe_modern | + Megalith photos | 0.945 | 0.542 | 0.806 | 0.162 | 0.906 | 0.788 |
| siglip_b | SigLIP2-B 224, same data | 0.949 | 0.530 | 0.799 | 0.169 | 0.916 | 0.813 |
| pe_diverse | + stock, Wikimedia, iNaturalist, flatter source weights | 0.947 | 0.596 | 0.808 | 0.129 | 0.894 | 0.835 |
| siglip_diverse | same data | 0.949 | 0.505 | 0.818 | 0.128 | 0.904 | 0.847 |
| siglip_color | + color changes | 0.951 | 0.608 | 0.813 | 0.131 | 0.902 | 0.835 |
| siglip_gentle | learning rate 2e-5 | 0.944 | 0.360 | 0.785 | 0.183 | 0.919 | 0.840 |
| pe_s_final | PE-Core-S 384, + drawings, color | 0.947 | 0.642 | 0.797 | 0.135 | 0.888 | 0.827 |
| siglip_final | SigLIP2-B 224, same data | 0.950 | 0.662 | 0.807 | 0.129 | 0.896 | 0.840 |
| pe_b224 | PE-Core-B 224, same data | 0.956 | 0.679 | 0.820 | 0.121 | 0.902 | 0.856 |
| siglip_b384 | SigLIP2-B 384, same data | 0.955 | 0.607 | 0.829 | 0.142 | 0.913 | 0.821 |
| **pe_b224_long** | pe_b224 for 2.5 epochs instead of 1.5 | **0.959** | 0.662 | **0.836** | **0.113** | 0.905 | 0.854 |
| pe_s224 | PE-Core-S at 224, 2.5 epochs, lite candidate | 0.938 | 0.519 | 0.771 | 0.164 | 0.893 | 0.796 |

\* scored on a fixed sample of 6,097 images.

What each step taught:

1. **The data was the bigger problem, not ResNet-18.** The same architecture went from 0.588 to 0.864 on new data.
   Stronger pretrained backbones added another 0.09.
2. **The face split is not worth keeping.** On core images with a face, v1's face model does beat its general model
   (0.711 vs 0.546), but one PE model reaches 0.94 there without routing. It also removes OpenCV from the service.
3. **Validation says almost nothing.** Every run has validation AUROC near 0.999 while the benchmark shows 0.94-0.96.
   Sources seen in training get 1-4% false positives, new ones 13-41%.
4. **False positives come from style, not from file quality.** With real photos mostly from Flickr, the model learned
   "polished photo = AI". Adding different real sources cut FPR from 0.198 to 0.12. More of the same source
   did not: mining hard photos in CommonCatalog found only 0.5% misjudged.
5. **The whole image beats native-resolution crops** on new generators (0.800 vs 0.764 on fresh), and is one forward pass.
6. **Ensembles add little.** The best pair reaches 0.961 and four models 0.962, for two and four times the CPU time.
7. **Training longer still helped a little** (0.956 to 0.959), with nearly the same fresh result.

## Final results

`litmus-image` v2.0 is `pe_b224_long`. `pe_s224` is the lite candidate.

| | litmus-image v2.0 | lite candidate | v1.0 | Smaug* | CommFor* |
|---|---|---|---|---|---|
| Headline AUROC | 0.959 | 0.938 | 0.588 | 0.902 | 0.819 |
| TPR at 1% FPR | 0.662 | 0.519 | 0.033 | 0.573 | - |
| TPR at 5% FPR | 0.836 | 0.771 | 0.106 | 0.733 | - |
| Core AUROC | 0.973 | 0.954 | 0.610 | - | - |
| Wild AUROC | 0.955 | 0.938 | 0.538 | - | - |
| Social AUROC | 0.951 | 0.926 | 0.605 | - | - |
| Fresh AUROC | 0.854 | 0.796 | 0.565 | 0.806 | 0.594 |
| Untouched files, AUROC | 0.966 | 0.943 | 0.624 | - | - |
| CPU p50, forward pass, 2 threads | 315 ms | 96 ms | 45 ms | - | - |
| fp16 size | 186 MB | 47 MB | 90 MB (fp32) | - | - |

\* the best public detectors tested, on a fixed sample of 6,097 images (fresh: all 562). CommFor is Community Forensics.

v1 latency leaves out its face detector. The robustness views stay within 0.952-0.961 for v2.0. The service code scored all
20,243 original benchmark files without a failure, and the gRPC server answers in about 0.42 s per image.

### Operating point

`calibrate.py` fits scale and bias on the public 80% and reports the private 20%:

| Setting | FPR, untouched files | TPR, untouched files | FPR, `norm` | TPR, `norm` | AI confidence |
|---|---|---|---|---|---|
| balanced (real and AI equally likely) | 9.0% | 91.1% | 10.6% | 90.5% | up to 0.94 |
| **strict** (`--target-fpr 0.05`) | 3.9% | 83.9% | 4.8% | 83.7% | 0.5-0.68 |
| v1.0, at 0.5 on all rows | 8.5% | 22.3% | 16.9% | 26.3% | - |

The extension shows a verdict on every image, so a wrong "AI" on a real photo is the worst error and strict is the default.
Its scores are honest if about 12% of the images are AI. That caps AI confidence near 0.68, because the logits saturate:
obvious and less obvious AI images get almost the same score. `--target-fpr 1` gives the balanced setting.

### Known weaknesses

- **Fresh images from current models** are the hardest slice. The AI and real image share one description, so the
  subject gives nothing away.
- **Polished real photos** (Unsplash, studio portraits, food) and **digital art and comics** cause most false positives.
  The pool only has simple CC0 drawings, no human digital paintings or comics.
- **FLUX.2 Klein, Recraft v3, GPT Image 2** are the hardest held-out generators.
- **Label noise.** Some "real" social images look AI-made, one even has a visible Gemini watermark. Labels were left as they are.
- The benchmark also picked the winner among the runs above, so its numbers are slightly optimistic. The private 20%
  was only kept out of the calibration.
- Tampered or partly generated images are not a training target.

## Practical notes

- The Kaggle input mount gives about 20 random reads per second. Copy the inputs to `/tmp` first (25 GB in about 100 s).
- Augmentation needs about 3x more CPU than a T4 session has. Render it beforehand on CPU kernels.
- PD12M has one source name per museum. Merge them before balancing, or museum scans become 75% of the real class.
- One endless SVG can hang a whole kernel. `build_train.py` gives each drawing 15 seconds.
- OpenRouter reserves much more than the price for each open request. With a small budget send one at a time.
- Smaug needs FP32 and handles 1.8 images per second on a T4, so it was scored on a fixed sample.
- Fresh generations cost about $1.98 on OpenRouter.

## Reproducing

Heavy steps run as private Kaggle kernels. `kaggle/push.py` embeds the shared modules into the script and pushes it.
At most 5 CPU and 2 GPU sessions run at once. Embed `views.py` and `stream.py` wherever the script imports them.

```bash
cd model/image_v2/kaggle

# benchmark
python push.py build_bench/build_bench.py cfx-img-bench-core CFX_PART=core with:../views.py with:stream.py
python -I ../fresh.py --help        # paired generations, needs OPENROUTER_TOKEN
python push.py audit/audit.py cfx-img-audit with:../views.py kernel:<owner>/cfx-img-bench-core ...

# training pool: build each part, then render it
python push.py build_train/build_train.py cfx-img-train-real-art CFX_PART=real_art with:../views.py with:stream.py
python push.py render_train/render_train.py cfx-img-render-real-art with:../views.py kernel:<owner>/cfx-img-train-real-art

# train (inputs: all rendered parts and the audit, which holds the rendered benchmark views)
python push.py train/train.py cfx-img-run-x gpu "CFX_RUNS=NAME=pe_b224,ARCH=vit_pe_core_base_patch16_224.fb,SIZE=224,LR=6e-5" \
    CFX_COLOR=0.4 with:../views.py kernel:<owner>/cfx-img-render-real-art ...

# evaluate, calibrate, check the service code on the original files
python ../evaluate.py --help
python ../calibrate.py --meta meta.parquet --run runs/pe_b224 --write
python push.py serve_check/serve_check.py cfx-img-serve-check CFX_MODEL=pe_b224 CFX_SHARD=0/6 \
    with:../../../inference/src/cogniflex_inference/detectors/photo.py kernel:<owner>/cfx-img-run-x ...
python push.py latency/latency.py cfx-img-latency
```

**Shipping:** upload `model.safetensors`, `config.json` and the card to the HF repo, tag it, set the commit SHA in
`inference/weights/models.json`, update the model tables, then start the service and send test images.

## Next steps

Highest value first:

1. **Human digital art and more modern photos** with clear licenses. Real-source diversity moved every metric more than
   any training setting.
2. **Generator metadata, C2PA and image fusion** (COGNIFLEX-40, 41, 43). They are exact where the model is only likely.
3. **Refresh the fresh slice** with new generators every few months.
4. **Distill** the best ensemble into one model.
