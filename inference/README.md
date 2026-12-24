# Cogniflex inference service

Runs the Cogniflex detection models. The [backend](../backend/README.md) sends it text and images over gRPC and gets back a class (`human` or `ai`) with a confidence score. Written in Python with PyTorch, runs on CPU.

## Models

| Content | Model | Hugging Face |
|---|---|---|
| Text | DeBERTa-v3 with a custom classification head, reads the first 512 tokens | [cogniflex/litmus-text-en](https://huggingface.co/cogniflex/litmus-text-en) |
| Images | Two ResNet-18 models: one for pictures with a face, one for everything else | [cogniflex/litmus-image](https://huggingface.co/cogniflex/litmus-image) |

Video requests are answered with an `UNIMPLEMENTED` error.

## Run

```bash
cd inference
just sync                    # install dependencies
just download-models         # download the models into weights/, about 330 MB
just run                     # start the server on port 50051
```

In another terminal, send something to it:

```bash
just test-text "some text"
just test-photo path/to/image.jpg
```

Run `just` to see all commands. `just docker` starts the service in Docker, where it is reachable only by the backend and not from your machine.

If the server crashes on images with an OpenCL or ROCm error, turn off GPU use in OpenCV: `OPENCV_OPENCL_RUNTIME=disabled just run`.

## Configuration

- `GRPC_HOST` and `GRPC_PORT` in the root `.env` - address to listen on, `[::]:50051` by default
- [`config.yaml`](config.yaml) - model paths, message size limit, number of threads and parallel requests

## Updating a model

Model files are not stored in Git. [`weights/models.json`](weights/models.json) lists the Hugging Face repositories and the exact revision of each, so every install gets the same files.

1. Upload the new files to the model repository
2. Put the new commit hash into `revision` in `weights/models.json`
3. Run `just download-models` and restart the service

