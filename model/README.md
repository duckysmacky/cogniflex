# Cogniflex models

Research workspace where the Cogniflex detection models are explored, trained and evaluated. Nothing here runs in production: finished models are published on Hugging Face and served by the [inference service](../inference/README.md).

## Models

| Model | Architecture | Training data | Recorded result |
|---|---|---|---|
| [Text](https://huggingface.co/cogniflex/text-detector) | RoBERTa base with a custom head | [AI vs Human Text](https://www.kaggle.com/datasets/shanegerami/ai-vs-human-text), every 5th row (97,447 texts) | F1 0.994 |
| [Images, general](https://huggingface.co/cogniflex/image-detector) | ResNet-18 | [Tiny GenImage](https://www.kaggle.com/datasets/yangsangtai/tiny-genimage) (24,000 images) | 93.1% accuracy |
| [Images, faces](https://huggingface.co/cogniflex/image-detector) | ResNet-18 | [DeepDetect 2025](https://www.kaggle.com/datasets/ayushmandatta1/deepdetect-2025) (90,409 images) | 88.1% accuracy |

Read these numbers with care. They were measured on held-out parts of the same datasets, which were also used to decide when to stop training. Results on other sources, languages and newer AI generators were not measured and are likely much lower. The model cards on Hugging Face have the full training details.

There is no video model yet, only early experiments in `utils/video_utils/`.

## Structure

- `notebooks/` - data exploration and training
  - `texts_detection.ipynb` - text model
  - `general_model_images.ipynb` and `face_model_images.ipynb` - image models
  - `models_optimization.ipynb` - making the models smaller for production
- `utils/` - helpers for loading data, training and visualization
- `prod_utils/` - model code prepared for the inference service
- `workflow_model/` - script that checks a trained model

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
