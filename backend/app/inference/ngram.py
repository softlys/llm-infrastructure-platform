"""A real conditional word model for development. It learns from bundled prose."""

import random
import re
from collections import Counter, defaultdict
from collections.abc import Iterator
from pathlib import Path

from app.contracts import Chat


def tokenize(text: str) -> list[str]:
    return re.findall(r"[\w'-]+|[^\s\w]", text.lower())


class Trigram:
    """Trigram counts with bigram and sentence-start backoff."""

    def __init__(self, corpus: str):
        self.pairs: dict[tuple[str, ...], Counter[str]] = defaultdict(Counter)
        self.starts: Counter[str] = Counter()
        for sentence in corpus.splitlines():
            tokens = tokenize(sentence)
            if tokens:
                self.starts[tokens[0]] += 1
            for i, word in enumerate(tokens):
                for size in (1, 2):
                    if i >= size:
                        self.pairs[tuple(tokens[i - size : i])][word] += 1

    def complete(self, chat: Chat) -> Iterator[str]:
        prompt = tokenize(chat.messages[-1].content.rstrip(".?! "))
        seed = prompt[-2:]
        temperature = 1.0 if chat.temperature is None else chat.temperature
        for i in range(chat.max_tokens):
            counts = self.pairs.get(tuple(seed)) or self.pairs.get(tuple(seed[-1:])) or self.starts
            if temperature <= 0.001:
                word = counts.most_common(1)[0][0]
            else:
                scale = max(counts.values())
                weights = [(n / scale) ** (1 / temperature) for n in counts.values()]
                word = random.choices(list(counts), weights=weights, k=1)[0]
            if not i or word in {",", ".", ":", ";"}:
                yield word.capitalize()
            else:
                yield " " + word
            if word == ".":
                break
            seed = [*seed[-1:], word]


LOCAL_MODEL = Trigram(Path(__file__).with_name("corpus.txt").read_text(encoding="utf-8"))
