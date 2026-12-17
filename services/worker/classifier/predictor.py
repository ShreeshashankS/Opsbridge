"""Loading and running the intent classifier.

Self-contained by design: it reads paths and the confidence threshold from the
environment, so the identical file works in the API image (for the
CLASSIFY_INLINE development path) and in the worker image.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass
from typing import Any

import joblib
import numpy as np

from classifier.preprocess import PREPROCESSING_VERSION, clean_text

logger = logging.getLogger(__name__)


class ModelUnavailableError(RuntimeError):
    """Raised when the trained artifact is missing or unreadable.

    The worker turns this into a clear operational error and leaves the ticket
    untouched. It never substitutes a made-up prediction.
    """


@dataclass(frozen=True, slots=True)
class PredictionResult:
    intent: str
    confidence: float
    runner_up_intent: str | None
    runner_up_confidence: float | None
    model_version: str
    is_low_confidence: bool


class Predictor:
    """A thin wrapper around the fitted scikit-learn pipeline."""

    def __init__(
        self,
        artifact_path: str,
        metadata_path: str,
        confidence_threshold: float,
    ) -> None:
        self.artifact_path = artifact_path
        self.metadata_path = metadata_path
        self.confidence_threshold = confidence_threshold

        if not os.path.exists(artifact_path):
            raise ModelUnavailableError(
                f"Model artifact not found at {artifact_path}. "
                "Run `make train` to produce it before starting the worker."
            )

        self.pipeline = joblib.load(artifact_path)
        self.metadata: dict[str, Any] = self._load_metadata(metadata_path)

        self.model_version: str = str(self.metadata.get("model_version", "unknown"))
        self.labels: list[str] = [str(label) for label in self.pipeline.classes_]

        artifact_preprocessing = self.metadata.get("preprocessing_version")
        if artifact_preprocessing and artifact_preprocessing != PREPROCESSING_VERSION:
            # Not fatal — but it means the artifact was fitted on text cleaned
            # differently from what this process will feed it, which degrades
            # accuracy silently. Loud enough to notice, quiet enough to serve.
            logger.warning(
                "Preprocessing version mismatch: artifact=%s code=%s. "
                "Retrain to realign them.",
                artifact_preprocessing,
                PREPROCESSING_VERSION,
            )

        logger.info(
            "Classifier loaded",
            extra={
                "model_version": self.model_version,
                "num_labels": len(self.labels),
                "confidence_threshold": self.confidence_threshold,
                "preprocessing_version": PREPROCESSING_VERSION,
            },
        )

    @staticmethod
    def _load_metadata(path: str) -> dict[str, Any]:
        try:
            with open(path, encoding="utf-8") as handle:
                data: dict[str, Any] = json.load(handle)
                return data
        except FileNotFoundError:
            # Metadata is used for reporting, not for inference. A missing file
            # degrades traceability but should not stop the service.
            logger.warning("Model metadata missing at %s; model_version will be 'unknown'", path)
            return {}
        except json.JSONDecodeError as exc:
            logger.warning("Model metadata at %s is not valid JSON: %s", path, exc)
            return {}

    def predict(self, text: str) -> PredictionResult:
        # The same function the training script applied. See classifier.preprocess.
        cleaned = clean_text(text)
        probabilities = self.pipeline.predict_proba([cleaned])[0]
        order = np.argsort(probabilities)[::-1]

        best_index = int(order[0])
        confidence = float(probabilities[best_index])
        intent = self.labels[best_index]

        runner_up_intent: str | None = None
        runner_up_confidence: float | None = None
        if len(order) > 1:
            runner_up_index = int(order[1])
            runner_up_intent = self.labels[runner_up_index]
            runner_up_confidence = float(probabilities[runner_up_index])

        return PredictionResult(
            intent=intent,
            confidence=confidence,
            runner_up_intent=runner_up_intent,
            runner_up_confidence=runner_up_confidence,
            model_version=self.model_version,
            is_low_confidence=confidence < self.confidence_threshold,
        )


_predictor: Predictor | None = None
_predictor_lock = threading.Lock()


def get_predictor() -> Predictor:
    """Process-wide singleton, loaded on first use.

    Loading is deferred so that importing this module (for the priority rules,
    say) never requires the model to exist.
    """
    global _predictor
    if _predictor is not None:
        return _predictor

    with _predictor_lock:
        if _predictor is None:
            _predictor = Predictor(
                artifact_path=os.environ.get("MODEL_ARTIFACT_PATH", "/ml/artifacts/model.joblib"),
                metadata_path=os.environ.get("MODEL_METADATA_PATH", "/ml/artifacts/model.json"),
                confidence_threshold=float(os.environ.get("CONFIDENCE_THRESHOLD", "0.55")),
            )
    return _predictor


def reset_predictor() -> None:
    """Drop the cached model. Used by tests that swap artifacts."""
    global _predictor
    with _predictor_lock:
        _predictor = None
