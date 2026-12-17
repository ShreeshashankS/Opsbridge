"""Train and compare intent classifiers on BANKING77.

Three candidates, chosen to answer different questions:

| Model | Why it is here |
|---|---|
| Multinomial Naive Bayes | The honest baseline. Minutes to run, hard to beat by accident, so it tells you whether the task is easy. |
| Logistic Regression | Interpretable and calibrated — `predict_proba` is meaningful, which the confidence threshold depends on. |
| Linear SVM (calibrated) | Often the strongest linear model on sparse TF-IDF; calibration is added so it can produce probabilities too. |

All three share the same TF-IDF configuration and the same text cleaning, so the
comparison is about the classifier, not about preprocessing differences.

The winner is chosen on a validation split carved out of train. The official
test split is scored exactly once, at the end.

    python training/train.py
    python training/train.py --no-grid      # single config per model, quick run
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ML_ROOT = Path(__file__).resolve().parents[1]

# `classifier` lives in the worker tree. It is copied into this image at /ml by
# ml/Dockerfile, and for host runs we fall back to the repository layout.
for _candidate in (ML_ROOT, ML_ROOT.parent / "services" / "worker"):
    if _candidate.exists() and str(_candidate) not in sys.path:
        sys.path.insert(0, str(_candidate))

from classifier.preprocess import PREPROCESSING_VERSION, clean_text  # noqa: E402

DEFAULT_DATA_DIR = ML_ROOT / "data" / "processed"
DEFAULT_ARTIFACT_DIR = ML_ROOT / "artifacts"

LATENCY_SAMPLE = 300


def _load_jsonl(path: Path) -> tuple[list[str], list[str]]:
    if not path.exists():
        raise FileNotFoundError(
            f"{path} is missing. Run `python training/fetch_data.py` first."
        )
    texts: list[str] = []
    labels: list[str] = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            record = json.loads(line)
            texts.append(record["text"])
            labels.append(record["label"])
    return texts, labels


def _tfidf():
    from sklearn.feature_extraction.text import TfidfVectorizer

    return TfidfVectorizer(
        lowercase=True,
        strip_accents="unicode",
        ngram_range=(1, 2),
        min_df=2,
        sublinear_tf=True,
    )


def _candidate_builders(no_grid: bool) -> list[dict[str, Any]]:
    """Return the candidate models with their hyperparameter grids."""
    return [
        {
            "name": "naive_bayes",
            "grid": [{"alpha": 0.1}] if no_grid else [{"alpha": 0.1}, {"alpha": 1.0}],
        },
        {
            "name": "logistic_regression",
            # scikit-learn 1.10 deprecated `C` on LogisticRegression in favour
            # of `alpha`; alpha = 1/C gives identical results.
            "grid": (
                [{"alpha": 0.1}] if no_grid else [{"alpha": 0.25}, {"alpha": 0.1}]
            ),
        },
        {
            "name": "linear_svc",
            "grid": [{"C": 1.0}] if no_grid else [{"C": 0.5}, {"C": 1.0}],
        },
    ]


def _build(name: str, params: dict[str, Any]):
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.linear_model import LogisticRegression
    from sklearn.naive_bayes import MultinomialNB
    from sklearn.pipeline import Pipeline
    from sklearn.svm import LinearSVC

    if name == "naive_bayes":
        classifier = MultinomialNB(**params)
    elif name == "logistic_regression":
        classifier = LogisticRegression(
            max_iter=2000, solver="lbfgs", random_state=42, **params
        )
    elif name == "linear_svc":
        # Calibration is not optional here: the confidence threshold and the
        # human-review rule both need probabilities, and a bare LinearSVC only
        # produces decision-function margins that are not on a probability scale.
        classifier = CalibratedClassifierCV(
            LinearSVC(random_state=42, **params), cv=3, method="sigmoid"
        )
    else:  # pragma: no cover - guarded by the caller
        raise ValueError(f"Unknown model: {name}")

    return Pipeline([("tfidf", _tfidf()), ("clf", classifier)])


def _score(pipeline, texts: list[str], labels: list[str]) -> dict[str, float]:
    from sklearn.metrics import accuracy_score, f1_score, precision_score, recall_score

    predictions = pipeline.predict(texts)
    return {
        "accuracy": round(float(accuracy_score(labels, predictions)), 4),
        "macro_precision": round(
            float(precision_score(labels, predictions, average="macro", zero_division=0)), 4
        ),
        "macro_recall": round(
            float(recall_score(labels, predictions, average="macro", zero_division=0)), 4
        ),
        "macro_f1": round(float(f1_score(labels, predictions, average="macro")), 4),
        "weighted_f1": round(
            float(f1_score(labels, predictions, average="weighted")), 4
        ),
    }


def _latency_ms(pipeline, texts: list[str]) -> dict[str, float]:
    """Per-message prediction latency, including preprocessing.

    Measured one message at a time because that is how the API and the worker
    call it; batched throughput would flatter the number into uselessness.
    """
    sample = texts[:LATENCY_SAMPLE]
    if not sample:
        return {"mean": 0.0, "p50": 0.0, "p95": 0.0, "samples": 0}

    durations: list[float] = []
    for text in sample:
        started = time.perf_counter()
        pipeline.predict_proba([clean_text(text)])
        durations.append((time.perf_counter() - started) * 1000)

    durations.sort()
    return {
        "mean": round(sum(durations) / len(durations), 3),
        "p50": round(durations[len(durations) // 2], 3),
        "p95": round(durations[int(len(durations) * 0.95) - 1], 3),
        "samples": len(durations),
    }


def _confusions(pipeline, texts: list[str], labels: list[str], limit: int = 10):
    from collections import Counter as PairCounter

    predictions = pipeline.predict(texts)
    pairs: PairCounter[str] = PairCounter(
        f"{truth} -> {predicted}"
        for truth, predicted in zip(labels, predictions, strict=True)
        if truth != predicted
    )
    return [{"pair": pair, "count": count} for pair, count in pairs.most_common(limit)]


def _per_class_report(pipeline, texts: list[str], labels: list[str]) -> dict[str, Any]:
    from sklearn.metrics import classification_report

    return classification_report(
        labels, pipeline.predict(texts), zero_division=0, output_dict=True
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train the BANKING77 intent classifier")
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--artifact-dir", type=Path, default=DEFAULT_ARTIFACT_DIR)
    parser.add_argument("--no-grid", action="store_true", help="One config per model")
    parser.add_argument("--confidence-threshold", type=float, default=0.55)
    args = parser.parse_args(argv)

    try:
        import joblib
        import sklearn
    except ImportError:
        print(
            "Training dependencies are missing. Install with: "
            "pip install -r ml/requirements.txt",
            file=sys.stderr,
        )
        return 1

    print(f"scikit-learn {sklearn.__version__}")

    train_texts, train_labels = _load_jsonl(args.data_dir / "train.jsonl")
    val_texts, val_labels = _load_jsonl(args.data_dir / "validation.jsonl")
    test_texts, test_labels = _load_jsonl(args.data_dir / "test.jsonl")

    print(
        f"train {len(train_texts)} | validation {len(val_texts)} | test {len(test_texts)}"
    )
    print(f"preprocessing version {PREPROCESSING_VERSION}")

    # Clean once, up front. Cleaning is deterministic and cheap, and doing it
    # here keeps the fitted pipeline free of a custom transformer that would
    # have to be importable at unpickle time.
    train_clean = [clean_text(text) for text in train_texts]
    val_clean = [clean_text(text) for text in val_texts]
    test_clean = [clean_text(text) for text in test_texts]

    results: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None

    for candidate in _candidate_builders(args.no_grid):
        name = candidate["name"]
        for params in candidate["grid"]:
            pipeline = _build(name, params)
            pipeline.fit(train_clean, train_labels)
            scores = _score(pipeline, val_clean, val_labels)

            print(
                f"  {name:<20} {params!s:<18} -> "
                f"val acc {scores['accuracy']:.4f}  macro-F1 {scores['macro_f1']:.4f}"
            )

            results.append({"model": name, "params": params, "validation": scores})

            if best is None or scores["macro_f1"] > best["validation"]["macro_f1"]:
                best = {"model": name, "params": params, "validation": scores}

    assert best is not None
    print(f"\nBest on validation: {best['model']} {best['params']}")

    # Refit on train + validation. Hyperparameters were chosen without the test
    # split; the test split is scored once, below.
    refit_clean = train_clean + val_clean
    refit_labels = train_labels + val_labels
    pipeline = _build(best["model"], best["params"])
    pipeline.fit(refit_clean, refit_labels)

    test_scores = _score(pipeline, test_clean, test_labels)
    print(
        f"Held-out test:     accuracy {test_scores['accuracy']:.4f}  "
        f"macro-P {test_scores['macro_precision']:.4f}  "
        f"macro-R {test_scores['macro_recall']:.4f}  "
        f"macro-F1 {test_scores['macro_f1']:.4f}"
    )

    latency = _latency_ms(pipeline, test_texts)
    print(f"Inference latency: {latency['p50']}ms p50, {latency['p95']}ms p95")

    report = _per_class_report(pipeline, test_clean, test_labels)
    weakest = sorted(
        (
            (label, metrics)
            for label, metrics in report.items()
            if isinstance(metrics, dict) and label not in {"macro avg", "weighted avg"}
        ),
        key=lambda item: item[1].get("f1-score", 0.0),
    )[:5]

    print("\nWeakest intents on the test set:")
    for label, metrics in weakest:
        print(f"  {label:<45} F1 {metrics.get('f1-score', 0.0):.3f}")

    args.artifact_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = args.artifact_dir / "model.joblib"
    joblib.dump(pipeline, artifact_path)

    fingerprint = hashlib.sha256(
        json.dumps({"model": best["model"], "params": best["params"]}, sort_keys=True).encode()
        + str(len(refit_clean)).encode()
    ).hexdigest()[:6]
    model_version = f"{best['model']}-{datetime.now(UTC).strftime('%Y%m%d')}-{fingerprint}"

    metadata = {
        "model_version": model_version,
        "trained_at": datetime.now(UTC).isoformat(),
        "algorithm": best["model"],
        "hyperparameters": best["params"],
        "sklearn_version": sklearn.__version__,
        "preprocessing_version": PREPROCESSING_VERSION,
        "validation": best["validation"],
        "test": test_scores,
        "latency_ms": latency,
        "per_class": {
            label: {
                "precision": metrics.get("precision"),
                "recall": metrics.get("recall"),
                "f1": metrics.get("f1-score"),
                "support": metrics.get("support"),
            }
            for label, metrics in report.items()
            if isinstance(metrics, dict) and label not in {"macro avg", "weighted avg"}
        },
        "candidates": results,
        "labels": sorted(pipeline.classes_.tolist()),
        "confidence_threshold": args.confidence_threshold,
        "dataset": {
            "name": "PolyAI/banking77",
            "license": "CC BY 4.0",
            "train_examples": len(train_texts),
            "validation_examples": len(val_texts),
            "test_examples": len(test_texts),
        },
        "top_confusions": _confusions(pipeline, test_clean, test_labels),
        "notes": (
            "Test metrics are computed on the official BANKING77 test split, which "
            "was not used for tuning. The pipeline was refitted on train+validation "
            "after hyperparameter selection. Text is cleaned with "
            f"classifier.preprocess.clean_text v{PREPROCESSING_VERSION}; the "
            "predictor applies the identical function."
        ),
    }

    metadata_path = args.artifact_dir / "model.json"
    with metadata_path.open("w", encoding="utf-8") as handle:
        json.dump(metadata, handle, indent=2, default=str)

    print(f"\nArtifact   {artifact_path}")
    print(f"Metadata   {metadata_path}")
    print(f"Version    {model_version}")

    # A quick sanity check that the artifact round-trips through the same code
    # path the worker uses. Better to find this here than in a container.
    try:
        import joblib as _joblib

        reloaded = _joblib.load(artifact_path)
        probe = reloaded.predict_proba([clean_text("my card was stolen")])
        print(f"Artifact reload OK, {len(reloaded.classes_)} classes, "
              f"probe confidence {float(probe.max()):.3f}")
    except Exception as exc:  # noqa: BLE001 - reported, not raised
        print(f"WARNING: artifact reload failed: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    sys.exit(main())
