"""Exploratory data analysis for BANKING77.

Answers the questions you should ask before trusting any model trained on this
data: is the dataset balanced, how long are the messages, which words dominate,
and which intents are so alike that no linear model will reliably separate them.

The "confusion between similar categories" section needs no trained model: it
measures cosine similarity between per-intent TF-IDF centroids. Two intents whose
centroids are close are the pairs a classifier is most likely to swap, and that
can be known before spending a single fit.

    python evaluation/eda.py
    python evaluation/eda.py --sample 20
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parents[1]

for _candidate in (ML_ROOT, ML_ROOT.parent / "services" / "worker"):
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from classifier.preprocess import clean_text  # noqa: E402

DEFAULT_DATA_DIR = ML_ROOT / "data" / "processed"
DEFAULT_OUTPUT = ML_ROOT / "artifacts" / "eda.json"

_TOKEN = re.compile(r"[a-z<][a-z0-9_<>]*")


def _load(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing. Run `python training/fetch_data.py`.")
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def _percentile(values: list[int], fraction: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * fraction))
    return ordered[index]


def _length_summary(lengths: list[int]) -> dict[str, float]:
    if not lengths:
        return {"min": 0, "p50": 0, "p90": 0, "max": 0, "mean": 0.0}
    return {
        "min": min(lengths),
        "p50": _percentile(lengths, 0.50),
        "p90": _percentile(lengths, 0.90),
        "max": max(lengths),
        "mean": round(sum(lengths) / len(lengths), 2),
    }


def _centroid_similarity(rows: list[dict], top_n: int) -> list[dict[str, object]]:
    """Most similar intent pairs, by cosine similarity of TF-IDF centroids."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity

    texts = [clean_text(row["text"]) for row in rows]
    labels = [row["label"] for row in rows]

    vectorizer = TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)
    matrix = vectorizer.fit_transform(texts)

    label_index: dict[str, int] = {}
    centroids = []
    for label in sorted(set(labels)):
        indices = [i for i, value in enumerate(labels) if value == label]
        label_index[label] = len(centroids)
        centroids.append(matrix[indices].mean(axis=0))

    import numpy as np

    stacked = np.vstack([np.asarray(c) for c in centroids])
    similarity = cosine_similarity(stacked)

    names = list(label_index)

    pairs: list[dict[str, object]] = []
    for i, left in enumerate(names):
        for right in names[i + 1 :]:
            pairs.append(
                {
                    "left": left,
                    "right": right,
                    "similarity": round(float(similarity[label_index[left], label_index[right]]), 4),
                }
            )

    pairs.sort(key=lambda item: float(item["similarity"]), reverse=True)
    return pairs[:top_n]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="EDA for BANKING77")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--sample", type=int, default=10, help="Rows to print per section")
    args = parser.parse_args(argv)

    train = _load(args.data_dir / "train.jsonl")
    validation = _load(args.data_dir / "validation.jsonl")
    test = _load(args.data_dir / "test.jsonl")
    everything = train + validation + test

    print(f"rows: train {len(train)}, validation {len(validation)}, test {len(test)}")
    print(f"distinct intents: {len({row['label'] for row in everything})}")

    # --- class distribution -------------------------------------------------
    counts = Counter(row["label"] for row in train)
    smallest, largest = min(counts.values()), max(counts.values())
    print("\n== Class distribution (train) ==")
    print(f"  min {smallest}  max {largest}  ratio {largest / smallest:.2f}x")
    print("  rarest:")
    for label, count in counts.most_common()[-args.sample :]:
        print(f"    {label:<45} {count}")

    # --- message length -----------------------------------------------------
    char_lengths = [len(row["text"]) for row in everything]
    word_lengths = [len(row["text"].split()) for row in everything]
    print("\n== Message length ==")
    print(f"  characters {_length_summary(char_lengths)}")
    print(f"  words      {_length_summary(word_lengths)}")

    # --- frequent words -----------------------------------------------------
    tokens: Counter[str] = Counter()
    for row in everything:
        tokens.update(_TOKEN.findall(clean_text(row["text"])))
    print("\n== Most frequent tokens (after cleaning) ==")
    for token, count in tokens.most_common(args.sample):
        print(f"  {token:<20} {count}")

    # --- distinguishability signal -----------------------------------------
    print("\n== Most confusable intent pairs (TF-IDF centroid cosine) ==")
    pairs = _centroid_similarity(train, args.sample)
    for pair in pairs:
        print(f"  {pair['similarity']:.3f}  {pair['left']} <-> {pair['right']}")

    report = {
        "rows": {"train": len(train), "validation": len(validation), "test": len(test)},
        "intents": len(counts),
        "class_distribution": {
            "min": smallest,
            "max": largest,
            "ratio": round(largest / smallest, 3),
            "counts": dict(counts.most_common()),
        },
        "length_characters": _length_summary(char_lengths),
        "length_words": _length_summary(word_lengths),
        "top_tokens": dict(tokens.most_common(50)),
        "most_similar_intent_pairs": pairs,
        "note": (
            "Centroid similarity is a proxy for confusability, computed without a "
            "trained classifier. Actual confusions are measured in model.json "
            "under top_confusions."
        ),
    }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\nWritten to {args.output}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
