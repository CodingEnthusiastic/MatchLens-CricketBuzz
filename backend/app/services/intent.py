import re
from enum import StrEnum
from pathlib import Path

from app.config import Settings


class Intent(StrEnum):
    MATCH_STATISTICS = "MATCH_STATISTICS"
    MATCH_RECAP = "MATCH_RECAP"
    MOMENTUM_ANALYSIS = "MOMENTUM_ANALYSIS"
    PLAYER_COMPARISON = "PLAYER_COMPARISON"
    CRICKET_RULES = "CRICKET_RULES"
    GENERAL_MATCH_QUERY = "GENERAL_MATCH_QUERY"


# Checked in order. Counting questions come first, so "how many wides" is about
# this match and not about the Laws. Whole words only: "last" is not in "blast".
PATTERNS = [
    (Intent.MATCH_STATISTICS, r"how (many|much)|what('s| is) the (current )?(score|target|required|run rate)"),
    (Intent.CRICKET_RULES, r"rules?|laws?|legal|no[- ]?balls?|wides?|free hits?|drs|umpire'?s call|lbw|powerplay (rules?|restrictions?)"),
    (Intent.PLAYER_COMPARISON, r"compare|comparison|versus|vs|better (batter|batsman|bowler)"),
    (Intent.MOMENTUM_ANALYSIS, r"why|momentum|dropp?(ed|ing)?|slow(ed|ing)?|surge|pressure|turning point|run rate|partnerships?"),
    (Intent.MATCH_RECAP, r"what happened|last|recap|summar(y|ise|ize)|catch me up"),
    (Intent.MATCH_STATISTICS, r"scored?|runs?|wickets?|overs?|required|target|dot balls?|boundar(y|ies)"),
]


def classify(question: str) -> Intent:
    text = question.lower().replace("\u2019", "'")
    for intent, pattern in PATTERNS:
        if re.search(rf"\b(?:{pattern})\b", text):
            return intent
    return Intent.GENERAL_MATCH_QUERY


class IntentClassifier:
    def __init__(self, settings: Settings):
        self._model = None
        self._tokenizer = None
        self._labels = list(Intent)
        self.source = "heuristic_fallback"
        if settings.intent_model_path and Path(settings.intent_model_path).exists():
            try:
                from transformers import AutoModelForSequenceClassification, AutoTokenizer
                self._tokenizer = AutoTokenizer.from_pretrained(settings.intent_model_path)
                self._model = AutoModelForSequenceClassification.from_pretrained(settings.intent_model_path)
                self.source = "peft_model"
            except (ImportError, OSError, ValueError):
                self._model = None

    def predict(self, question: str) -> Intent:
        if self._model is not None and self._tokenizer is not None:
            import torch
            encoded = self._tokenizer(question, return_tensors="pt", truncation=True)
            with torch.no_grad():
                label_id = int(self._model(**encoded).logits.argmax(dim=-1).item())
            return self._labels[label_id]
        return classify(question)
