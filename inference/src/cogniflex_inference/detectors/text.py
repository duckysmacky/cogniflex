import threading

import torch
from transformers import AutoConfig, AutoModel, AutoTokenizer
import torch.nn as nn


class RoBERTaDetector(nn.Module):
    def __init__(self, model_dir: str, dropout_rate: float = 0.3) -> None:
        super().__init__()
        # Architecture only: the fine-tuned checkpoint provides every weight
        self.roberta = AutoModel.from_config(AutoConfig.from_pretrained(model_dir))
        hidden_size = self.roberta.config.hidden_size

        self.classifier = nn.Sequential(
            nn.Dropout(dropout_rate),
            nn.Linear(hidden_size, 256),
            nn.ReLU(),
            nn.Dropout(dropout_rate),
            nn.Linear(256, 2)
        )

    def forward(self, input_ids, attention_mask):
        output = self.roberta(input_ids, attention_mask=attention_mask)
        cls_vector = output.last_hidden_state[:, 0, :]
        logits = self.classifier(cls_vector)
        return logits


class TextDetector:
    def __init__(self, model_weights_path: str, model_dir: str) -> None:
        self.device = torch.device('cuda' if torch.cuda.is_available() else 'cpu')
        self.tokenizer = AutoTokenizer.from_pretrained(model_dir)
        # The fast tokenizer mutates its truncation/padding state on every call and
        # raises "Already borrowed" when used from several threads; the model forward is safe.
        self._tokenizer_lock = threading.Lock()
        self.model = RoBERTaDetector(model_dir, dropout_rate=0.3)

        from safetensors.torch import load_file
        state_dict = load_file(model_weights_path)
        self.model.load_state_dict(state_dict)
        self.model.to(self.device)
        self.model.eval()

    def predict_text(self, text: str) -> tuple[float, int]:
        # The model is trained on whitespace-flattened text, so layout cannot act as an AI cue
        text = " ".join(text.split())

        with torch.no_grad():
            with self._tokenizer_lock:
                encoded = self.tokenizer(
                    text,
                    truncation=True,
                    padding=True,
                    max_length=512,
                    return_tensors='pt'
                )
            input_ids = encoded['input_ids'].to(self.device)
            attention_mask = encoded['attention_mask'].to(self.device)
            logits = self.model(input_ids, attention_mask)
            probs = torch.softmax(logits, dim=1)
            pred = torch.argmax(probs, dim=1).item()
            confidence = probs[0].max().item()
        return confidence, pred