"""Evaluate a trained artifact against the held-out test split.

Reports what the model is actually good at and where it fails: overall accuracy,
macro precision/recall/F1, the confusion matrix, per-intent performance, and
per-message inference latency.

    python evaluation/evaluate.py
    python evaluation/evaluate.py --artifact artifacts/model.joblib --worst 15
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ML_ROOT = Path(__file__).resolve().parents[1]

for _candidate in (ML_ROOT, ML_ROOT.parent / "services" / "worker"):
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from classifier.preprocess import clean_text  # noqa: E402


def _latency_ms(pipeline, texts: list[str], sample: int = 300) -> dict[str, float]:
    durations: list[float] = []
    for text in texts[:sample]:
        started = time.perf_counter()
        pipeline.predict_proba([clean_text(text)])
        durations.append((time.perf_counter() - started) * 1000)

    durations.sort()
    if not durations:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0}

    return {
        "mean": round(sum(durations) / len(durations), 3),
        "p50": round(durations[len(durations) // 2], 3),
        "p95": round(durations[int(len(durations) * 0.95) - 1], 3),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate the intent classifier")
    parser.add_argument(
        "--artifact", type=Path, default=ML_ROOT / "artifacts" / "model.joblib"
    )
    parser.add_argument(
        "--metadata", type=Path, default=ML_ROOT / "artifacts" / "model.json"
    )
    parser.add_argument("--data-dir", type=Path, default=ML_ROOT / "data" / "processed")
    parser.add_argument("--worst", type=int, default=10)
    args = parser.parse_args(argv)

    try:
        import joblib
        import pandas as pd
        from sklearn.metrics import (
            accuracy_score,
            classification_report,
            confusion_matrix,
            f1_score,
            precision_score,
            recall_score,
        )
    except ImportError:
        print(
            "Evaluation dependencies are missing. Install with: "
            "pip install -r ml/requirements.txt",
            file=sys.stderr,
        )
        return 1

    if not args.artifact.exists():
        print(f"No artifact at {args.artifact}. Run training first.", file=sys.stderr)
        return 1

    test_path = args.data_dir / "test.jsonl"
    if not test_path.exists():
        print(f"No test split at {test_path}. Run fetch_data.py first.", file=sys.stderr)
        return 1

    rows = [json.loads(line) for line in test_path.read_text(encoding="utf-8").splitlines()]
    frame = pd.DataFrame(rows)

    pipeline = joblib.load(args.artifact)

    # The predictor cleans text before it reaches the pipeline; evaluate the
    # same way or the numbers here will not match production.
    cleaned = [clean_text(text) for text in frame["text"].tolist()]
    predictions = pipeline.predict(cleaned)

    accuracy = accuracy_score(frame["label"], predictions)
    macro_p = precision_score(frame["label"], predictions, average="macro", zero_division=0)
    macro_r = recall_score(frame["label"], predictions, average="macro", zero_division=0)
    macro_f1 = f1_score(frame["label"], predictions, average="macro", zero_division=0)

    print("== Summary ==")
    print(f"  accuracy        {accuracy:.4f}")
    print(f"  macro precision {macro_p:.4f}")
    print(f"  macro recall    {macro_r:.4f}")
    print(f"  macro F1        {macro_f1:.4f}")

    if args.metadata.exists():
        metadata = json.loads(args.metadata.read_text(encoding="utf-8"))
        recorded = metadata.get("test", {}).get("accuracy")
        print(
            f"  model version   {metadata.get('model_version')} "
            f"(recorded test accuracy {recorded})"
        )

    latency = _latency_ms(pipeline, frame["text"].tolist())
    print(f"  latency         {latency['p50']}ms p50, {latency['p95']}ms p95 "
          f"({latency['mean']}ms mean)")

    print("\n== Classification report ==")
    print(classification_report(frame["label"], predictions, zero_division=0))

    per_intent = pd.DataFrame(
        classification_report(frame["label"], predictions, zero_division=0, output_dict=True)
    ).T
    per_intent = per_intent.drop(
        index=[index for index in per_intent.index if "avg" in index or "accuracy" in index],
        errors="ignore",
    )
    per_intent = per_intent.sort_values("f1-score")
    print(f"\n== {args.worst} weakest intents ==")
    print(per_intent.head(args.worst)[["precision", "recall", "f1-score", "support"]].to_string())

    labels = pipeline.classes_
    matrix = confusion_matrix(frame["label"], predictions, labels=labels)
    mistakes: list[tuple[str, str, int]] = []
    for true_index, true_label in enumerate(labels):
        for predicted_index, predicted_label in enumerate(labels):
            if true_index == predicted_index:
                continue
            count = int(matrix[true_index][predicted_index])
            if count:
                mistakes.append((str(true_label), str(predicted_label), count))

    mistakes.sort(key=lambda item: item[2], reverse=True)
    print("\n== Most common confusions ==")
    for truth, predicted, count in mistakes[: args.worst]:
        print(f"  {truth:<45} -> {predicted:<45} {count}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
