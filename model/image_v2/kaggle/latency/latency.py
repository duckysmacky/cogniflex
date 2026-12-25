"""CPU latency of candidate backbones with random weights: 2 threads, batch 1, forward pass only."""

import json
import statistics
import subprocess
import sys
import time

subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-U", "timm"], check=True)

import timm
import torch

CANDIDATES = {
    "resnet18": 224,
    "convnext_tiny": 384,
    "convnext_small": 384,
    "tf_efficientnetv2_s": 384,
    "vit_small_patch16_384": 384,
    "vit_small_patch14_reg4_dinov2": 448,
    "vit_base_patch14_reg4_dinov2": 336,
    "vit_base_patch14_reg4_dinov2#448": 448,
    "vit_base_patch16_siglip_224": 224,
    "vit_base_patch16_siglip_384": 384,
    "vit_base_patch16_siglip_512": 512,
    "vit_pe_core_small_patch16_384": 384,
    "vit_pe_core_small_patch16_384#224": 224,
    "vit_pe_core_base_patch16_224": 224,
}


def main() -> None:
    torch.set_num_threads(2)
    results = {}
    for name, size in CANDIDATES.items():
        try:
            arch = name.split("#")[0]
            extra = {"img_size": size} if arch.startswith("vit") else {}
            model = timm.create_model(arch, pretrained=False, num_classes=2, **extra).eval()
            image, times = torch.randn(1, 3, size, size), []
            with torch.inference_mode():
                for _ in range(12):
                    start = time.perf_counter()
                    model(image)
                    times.append((time.perf_counter() - start) * 1000)
            results[name] = {"size": size, "ms_p50": round(statistics.median(times[2:])),
                             "params_m": round(sum(p.numel() for p in model.parameters()) / 1e6, 1)}
        except Exception as error:
            results[name] = {"error": repr(error)[:200]}
        print(name, results[name], flush=True)
    with open("/kaggle/working/latency.json", "w") as file:
        json.dump(results, file, indent=1)
    print(subprocess.run("lscpu | grep 'Model name'", shell=True, capture_output=True, text=True).stdout)


if __name__ == "__main__":
    main()
