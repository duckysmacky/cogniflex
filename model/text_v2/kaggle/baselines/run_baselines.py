import gc
import html
import json
import os
import re
import traceback
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["HF_HUB_DOWNLOAD_TIMEOUT"] = "120"

import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import torch
from huggingface_hub import hf_hub_download
from safetensors.torch import load_file
from torch import Tensor, nn
from transformers import AutoConfig, AutoModel, AutoModelForCausalLM, AutoModelForSequenceClassification, AutoTokenizer

OUTPUT = Path("/kaggle/working")
REVISION = "3c6b2dc057695a310501f095296d306f5a898372"
REPOS = {
    "cogniflex": "cogniflex/litmus-text-lite-en",
    "fakespot": "fakespot-ai/roberta-base-ai-text-detection-v1",
    "hello_simpleai": "Hello-SimpleAI/chatgpt-detector-roberta",
    "desklib": "desklib/ai-text-detector-v1.01",
    "rasbt": "rasbt/ai-text-detector-modernbert",
    "tropa": "wasitaigeneratedcom/tropa-mini-ai-text-detector",
    "superannotate": "SuperAnnotate/ai-detector",
    "binoculars_raw": "Qwen/Qwen2.5-1.5B",
    "fastdetect_raw": "EleutherAI/gpt-neo-2.7B",
}
DIRECTION = {"binoculars_raw": "lower", "fastdetect_raw": "higher"}

HUMAN = [
    "ugh. left the keys in my other coat again. can you buzz me in? i'm downstairs by the bins",
    "Dad bought a canoe for $80 off Rick in 1996. It leaked on the left and we had to take turns with a yogurt tub.",
    "anyone else getting this on 6.2? rolled back to 6.1 and the weird click is gone. edit: nope it's back lol",
    "I said 4 not 5!! the bus leaves at 4:12 and i am NOT running up that hill again",
    "The pie came out kinda wet in the middle so I ate round the edges standing over the sink. Still pretty good tbh.",
    "Found a receipt in my library book. Two limes, cat litter, a drill bit. Marge, if that's yours, I'm on page 73.",
    "oh man i was at that gig too. couldn't see a thing from behind the pillar but my ears rang till thursday",
    "Mia - I put the spare towels in the dryer. Give it another ten mins, the big blue one takes forever. x",
    "My bike got nicked outside Aldi on Fri. Red Trek with one yellow pedal. If you see it round Leeds drop me a msg pls",
    "wait hang on, doesn't that make it 17 quid each? you counted Jo twice and she only had chips",
]
AI = [
    "Certainly! Here are three effective strategies for enhancing productivity. First, prioritize your tasks. Second, minimize distractions. Finally, take regular breaks to maintain focus and energy throughout the day.",
    "In today's rapidly evolving digital landscape, artificial intelligence plays a pivotal role in shaping the future of work. By leveraging innovative solutions, organizations can streamline operations and foster sustainable growth.",
    "As an AI language model, I do not have personal experiences or emotions. However, I can provide a comprehensive overview of the key factors that contribute to emotional well-being.",
    "In conclusion, renewable energy offers a promising pathway toward a more sustainable future. By embracing clean technologies and fostering collaboration, we can create a greener, healthier planet for generations to come.",
    "It is important to note that the ideal approach may vary depending on your individual needs and preferences. Consulting a qualified professional can help you make an informed decision.",
    "Effective communication is a cornerstone of successful teamwork. By fostering an environment of trust, transparency, and mutual respect, teams can overcome challenges and achieve their shared goals.",
    "Absolutely! Let's delve into the fascinating world of marine biodiversity. From vibrant coral reefs to mysterious deep-sea ecosystems, our oceans are home to a remarkable array of life.",
    "While social media offers numerous benefits, it also presents a unique set of challenges. Striking a balance between online engagement and real-world interactions is essential for maintaining mental well-being.",
    "Embarking on a journey of personal growth can be both exciting and challenging. By setting realistic goals and cultivating a positive mindset, you can unlock your full potential.",
    "In summary, a balanced diet, regular physical activity, and adequate sleep are essential components of a healthy lifestyle. Incorporating these habits into your daily routine can significantly enhance your overall quality of life.",
]


def inputs() -> pd.DataFrame:
    for path in Path("/kaggle/input").rglob("bench*.parquet"):
        if path.is_file() and "text" in pq.read_schema(path).names:
            return pd.read_parquet(path, columns=["row_id", "text"]).reset_index(drop=True)

    print("Using smoke sample", flush=True)
    ids = [f"{group}_{i}" for group in ("human", "ai") for i in range(10)]
    return pd.DataFrame({"row_id": ids, "text": HUMAN + AI})


def clean_text(text: str) -> str:
    text = re.sub(r"`{3}.*?`{3}", "", text, flags=re.S)
    text = re.sub(r"`[^`]*`|!\[.*?\]\(.*?\)", "", text)
    text = re.sub(r"\[([^\]]+)\]\(.*?\)", r"\1", text)
    text = re.sub(r"(\*\*|__)(.*?)\1", r"\2", text)
    text = re.sub(r"(\*|_)(.*?)\1", r"\2", text)
    text = re.sub(r"#+ ", "", text)
    text = re.sub(r"^>.*$", "", text, flags=re.M)
    text = re.sub(r"^(\s*[-*+]|\d+\.)\s+", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*_]{3,}\s*$", "", text, flags=re.M)
    text = html.unescape(re.sub(r"<.*?>", "", re.sub(r"\|.*?\|", "", text)))
    text = re.sub(r"[\n\t\r]|\^M", " ", text)
    return re.sub(" +", " ", text.replace(" ,", ","))


HOMOGLYPHS = str.maketrans(
    "\u0410\u0412\u0415\u041a\u041c\u041d\u041e\u0420\u0421\u0422\u0425"
    "\u0430\u0435\u043e\u0440\u0441\u0443\u0445\u0406\u0456"
    "\u0391\u0392\u0395\u0396\u0397\u0399\u039a\u039c\u039d\u039f\u03a1\u03a4\u03a5\u03a7\u03f9\u03bf",
    "ABEKMHOPCTXaeopcyxIiABEZHIKMNOPTYXCo",
)


def preprocess(text: str) -> str:
    import markdown
    from bs4 import BeautifulSoup

    text = text.replace("\u200b", "").translate(HOMOGLYPHS)
    text = BeautifulSoup(markdown.markdown(text), "html.parser").get_text()
    text = re.sub(r"https?://[a-zA-Z0-9$-_@.&+!*\\(),%]+", "", text)
    return " ".join(re.sub(r"\b[\w.%+-]+@[\w.-]+\.[a-zA-Z]{2,}\b", "", text).split())


class CustomDetector(nn.Module):
    def __init__(self, name: str, cache: str, revision: str) -> None:
        super().__init__()
        repo = REPOS[name]
        base = "FacebookAI/roberta-large" if name == "superannotate" else repo
        config = AutoConfig.from_pretrained(base, cache_dir=cache, revision=revision)
        size = config.hidden_size

        if name == "cogniflex":
            self.roberta = AutoModel.from_config(config)
            self.classifier = nn.Sequential(
                nn.Dropout(0.3), nn.Linear(size, 256), nn.ReLU(), nn.Dropout(0.3), nn.Linear(256, 2)
            )
        elif name == "superannotate":
            self.roberta = AutoModel.from_config(config, add_pooling_layer=False)
            self.dense = nn.Linear(size, 1)
        else:
            self.model = AutoModel.from_config(config)
            self.classifier = nn.Linear(size, getattr(config, "detector_num_labels", 1))

        path = hf_hub_download(repo, "model.safetensors", revision=revision, cache_dir=cache)
        self.load_state_dict(load_file(path))

    def forward(self, input_ids: Tensor, attention_mask: Tensor) -> Tensor:
        if hasattr(self, "roberta"):
            cls = self.roberta(input_ids, attention_mask=attention_mask)[0][:, 0]
            return self.dense(cls) if hasattr(self, "dense") else self.classifier(cls)

        hidden = self.model(input_ids, attention_mask=attention_mask)[0]
        mask = attention_mask.unsqueeze(-1).float()
        return self.classifier((hidden * mask).sum(1) / mask.sum(1))


def raw_score(logits: Tensor, ids: Tensor, mask: Tensor, observer: Tensor | None) -> Tensor:
    log_q = logits.float().log_softmax(-1)
    actual = log_q[:, :-1].gather(-1, ids[:, 1:, None]).squeeze(-1)
    valid = mask[:, 1:].bool()
    if observer is not None:
        # Only the numerator uses next-token alignment.
        expected = (observer.float().softmax(-1) * log_q).sum(-1)
        observed_mean = (actual * valid).sum(1) / valid.sum(1)
        expected_mean = (expected * mask).sum(1) / mask.sum(1)
        return observed_mean / expected_mean

    log_q = log_q[:, :-1]
    p = log_q.exp()
    mean = (p * log_q).sum(-1)
    variance = (p * (log_q - mean.unsqueeze(-1)).square()).sum(-1)
    return ((actual - mean) * valid).sum(1) / (variance * valid).sum(1).sqrt()


def run(name: str, texts: list[str], cache: str) -> tuple[np.ndarray, float]:
    if not texts:
        return np.empty(0), 0.0
    repo = REPOS[name]
    revision = REVISION if name == "cogniflex" else "main"
    tokenizer = AutoTokenizer.from_pretrained(repo, revision=revision, cache_dir=cache)
    tokenizer.padding_side = "right"
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token

    observer = None
    standard = name in {"fakespot", "hello_simpleai", "rasbt"}
    if name in DIRECTION:
        if name == "binoculars_raw":
            observer = AutoModelForCausalLM.from_pretrained(repo, dtype=torch.float16, cache_dir=cache)
            observer.to("cuda:1").eval()
            repo += "-Instruct"
        model = AutoModelForCausalLM.from_pretrained(repo, dtype=torch.float16, cache_dir=cache)
    elif standard:
        model = AutoModelForSequenceClassification.from_pretrained(
            repo, cache_dir=cache, use_safetensors=name != "hello_simpleai"
        )
        assert model.config.id2label[1].lower() in {"ai", "chatgpt"}
    else:
        model = CustomDetector(name, cache, revision)
    model.to("cuda:0").eval()

    @torch.inference_mode()
    def score(batch: list[str]) -> np.ndarray:
        if name == "fakespot":
            batch = [clean_text(t) for t in batch]
        elif name == "superannotate":
            batch = [preprocess(t) for t in batch]

        enc = tokenizer(batch, padding=True, truncation=True, max_length=512, return_tensors="pt")
        ids, mask = enc.input_ids.cuda(), enc.attention_mask.cuda()
        if name in DIRECTION:
            # Supply a prefix only for one-token texts. Empty texts have no target.
            if ids.size(1) < 2:
                ids = nn.functional.pad(ids, (0, 2 - ids.size(1)), value=tokenizer.eos_token_id)
                mask = nn.functional.pad(mask, (0, 2 - mask.size(1)))
            short = mask.sum(1) == 1
            ids[short, 1] = ids[short, 0]
            ids[short, 0] = tokenizer.eos_token_id
            mask[short, 1] = 1

        with torch.autocast("cuda", dtype=torch.float16):
            if name in DIRECTION:
                other = None
                if observer is not None:
                    other = observer(ids.to("cuda:1"), attention_mask=mask.to("cuda:1"), use_cache=False).logits
                logits = model(ids, attention_mask=mask, use_cache=False).logits
            elif standard:
                logits = model(ids, attention_mask=mask).logits
            else:
                logits = model(ids, mask)

        if name in DIRECTION:
            values = raw_score(logits, ids, mask, other.to(ids.device) if other is not None else None)
        elif name in {"superannotate", "desklib"}:
            values = logits[:, 0].float().sigmoid()
        elif name == "tropa":
            values = 1 - logits.float().softmax(-1)[:, 0]
        else:
            temperature = 1.56623 if name == "rasbt" else 1.0
            values = (logits.float() / temperature).softmax(-1)[:, 1]
        return values.cpu().numpy()

    size = 4 if name in DIRECTION else 16
    order = np.argsort([len(t) for t in texts])
    result = np.empty(len(texts), dtype=np.float32)
    warmup = ["Hi", "A short warm-up sentence."]
    if name in DIRECTION:
        warmup += ["A longer warm-up sentence. " * 120] * 2
    warm_scores = score(warmup)
    assert np.isfinite(warm_scores).all()
    if name in DIRECTION:
        np.testing.assert_allclose(warm_scores[1], score(warmup[1:2])[0], atol=0.05)
    score([warmup[1] * 4] * size)
    start = perf_counter()
    for i in range(0, len(order), size):
        indices = order[i:i + size]
        result[indices] = score([texts[j] for j in indices])
    elapsed = perf_counter() - start
    del model, observer
    return result, elapsed * 1000 / len(texts)


def main() -> None:
    data = inputs()
    texts = data["text"].tolist()
    scores = data[["row_id"]].copy()
    timings = {}
    print(len(texts), "rows,", torch.cuda.device_count(), "GPUs", flush=True)
    for name in REPOS:
        print("Starting", name, flush=True)
        scores[name] = np.nan
        if name in DIRECTION:
            scores[f"{name}_ai_direction"] = DIRECTION[name]
        try:
            with TemporaryDirectory() as cache:
                values, seconds = run(name, texts, cache)
            required = values[data["text"].ne("")] if name in DIRECTION else values
            assert np.isfinite(required).all()
            if name not in DIRECTION:
                assert ((values >= 0) & (values <= 1)).all()
            scores[name] = values
            timings[name] = seconds
            print(name, seconds, "s/1000", flush=True)
        except Exception:
            traceback.print_exc()
        finally:
            gc.collect()
            torch.cuda.empty_cache()

    scores.to_parquet(OUTPUT / "baseline_scores.parquet", index=False)
    (OUTPUT / "baseline_timing.json").write_text(json.dumps(timings, indent=2))


if __name__ == "__main__":
    main()
