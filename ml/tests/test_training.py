"""Pipeline smoke tests.

These run against a tiny in-memory corpus rather than BANKING77 so CI never needs
network access or a 13k-row download. They verify that the pipeline trains,
writes an artifact with the expected metadata, and that the artifact produces
sensible probabilities — not that it is accurate on real data.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

pytest.importorskip("sklearn", reason="training dependencies are not installed")

from training.fetch_data import _stratified_split
from training.train import main as train_main

CORPUS: dict[str, list[str]] = {
    "lost_or_stolen_card": [
        "I lost my card yesterday",
        "my wallet with the card was stolen",
        "card is missing, please block it",
        "someone stole my card and is using it",
        "I cannot find my card anywhere",
        "my card was taken from my bag",
        "please freeze my card, it is gone",
        "card stolen on the train",
    ],
    "exchange_rate": [
        "what exchange rate do you use",
        "the rate for euros today",
        "why is the exchange rate different",
        "exchange rate for dollars please",
        "the conversion rate looks wrong",
        "what rate am I getting for pounds",
        "rate applied to my currency exchange",
        "tell me today's exchange rate",
    ],
    "top_up_failed": [
        "my top up did not work",
        "topping up keeps failing",
        "the top up payment was rejected",
        "I cannot top up my account",
        "top up failed but money left my bank",
        "top up error again",
        "why did my top up fail",
        "unable to top up since yesterday",
    ],
}


def _write_corpus(directory: Path, *, per_label: int) -> None:
    directory.mkdir(parents=True, exist_ok=True)

    rows: list[dict[str, object]] = []
    for label, texts in CORPUS.items():
        for text in texts[:per_label]:
            rows.append({"text": text, "label": label, "label_id": 0})

    train, validation = _stratified_split(rows, fraction=0.25, seed=7)

    for name, split in [("train", train), ("validation", validation), ("test", rows)]:
        with (directory / f"{name}.jsonl").open("w", encoding="utf-8") as handle:
            for row in split:
                handle.write(json.dumps(row) + "\n")


def test_stratified_split_keeps_every_label() -> None:
    rows = [
        {"text": f"example {index}", "label": label, "label_id": 0}
        for label, texts in CORPUS.items()
        for index in range(len(texts))
    ]

    train, validation = _stratified_split(rows, fraction=0.25, seed=7)

    assert len(train) + len(validation) == len(rows)
    assert {row["label"] for row in train} == set(CORPUS)
    assert {row["label"] for row in validation} == set(CORPUS)


def test_training_writes_artifact_and_metadata(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    artifact_dir = tmp_path / "artifacts"
    _write_corpus(data_dir, per_label=8)

    exit_code = train_main(
        [
            "--data-dir",
            str(data_dir),
            "--artifact-dir",
            str(artifact_dir),
            "--no-grid",
            "--confidence-threshold",
            "0.55",
        ]
    )

    assert exit_code == 0
    assert (artifact_dir / "model.joblib").exists()

    metadata = json.loads((artifact_dir / "model.json").read_text(encoding="utf-8"))

    assert metadata["labels"] == sorted(CORPUS)
    assert metadata["confidence_threshold"] == 0.55
    assert 0.0 <= metadata["test"]["accuracy"] <= 1.0
    assert metadata["algorithm"] in {"naive_bayes", "logistic_regression", "linear_svc"}
    assert metadata["model_version"].startswith(metadata["algorithm"])
    assert metadata["preprocessing_version"]
    assert metadata["dataset"]["train_examples"] > 0
    # All three candidates are compared, and the comparison is recorded.
    assert len({entry["model"] for entry in metadata["candidates"]}) >= 3
    assert metadata["latency_ms"]["p50"] >= 0.0


def test_trained_pipeline_produces_normalised_probabilities(tmp_path: Path) -> None:
    import joblib

    from classifier.preprocess import clean_text

    data_dir = tmp_path / "data"
    artifact_dir = tmp_path / "artifacts"
    _write_corpus(data_dir, per_label=8)

    train_main(["--data-dir", str(data_dir), "--artifact-dir", str(artifact_dir), "--no-grid"])

    pipeline = joblib.load(artifact_dir / "model.joblib")
    probabilities = pipeline.predict_proba(
        [clean_text("I lost my bank card this morning")]
    )[0]

    assert abs(float(probabilities.sum()) - 1.0) < 1e-6
    top = int(probabilities.argmax())
    assert pipeline.classes_[top] == "lost_or_stolen_card"


def test_missing_data_is_reported_clearly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="fetch_data.py"):
        train_main(
            [
                "--data-dir",
                str(tmp_path / "nope"),
                "--artifact-dir",
                str(tmp_path / "artifacts"),
            ]
        )
