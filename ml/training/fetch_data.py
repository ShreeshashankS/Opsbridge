"""Fetch BANKING77 and write reproducible train/validation/test splits.

The dataset ships an official train/test split. We keep that split intact and
carve the validation set out of train only, so the test set is never seen during
tuning. Mixing all 13k rows and re-splitting would make the reported score
optimistic and incomparable with published results.

    python training/fetch_data.py
    python training/fetch_data.py --local-path /data/banking77

BANKING77 is licensed CC BY 4.0 (PolyAI). See the repository LICENSE file.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from collections import Counter
from pathlib import Path

DATASET_NAME = "PolyAI/banking77"
DEFAULT_OUTPUT = Path(__file__).resolve().parents[1] / "data" / "processed"


def _write_jsonl(path: Path, rows: list[dict[str, object]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def _label_names(dataset) -> list[str]:
    """Read the intent names out of the dataset's ClassLabel feature."""
    feature = dataset["train"].features["label"]
    names = getattr(feature, "names", None)
    if not names:
        raise RuntimeError(
            "The dataset does not expose label names; cannot build a readable intent map."
        )
    return list(names)


def _rows(dataset, names: list[str]) -> list[dict[str, object]]:
    return [
        {
            "text": row["text"],
            "label": names[int(row["label"])],
            "label_id": int(row["label"]),
        }
        for row in dataset
    ]


def _stratified_split(
    rows: list[dict[str, object]], *, fraction: float, seed: int
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """Split off a stratified validation set.

    Implemented directly rather than with sklearn so the file has no dependency
    on the training libraries and can run in a bare container.
    """
    by_label: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        by_label.setdefault(str(row["label"]), []).append(row)

    rng = random.Random(seed)
    train: list[dict[str, object]] = []
    validation: list[dict[str, object]] = []

    for label_rows in by_label.values():
        shuffled = list(label_rows)
        rng.shuffle(shuffled)
        cut = max(1, int(len(shuffled) * fraction))
        validation.extend(shuffled[:cut])
        train.extend(shuffled[cut:])

    rng.shuffle(train)
    rng.shuffle(validation)
    return train, validation


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch and split BANKING77")
    parser.add_argument(
        "--output-dir", type=Path, default=DEFAULT_OUTPUT, help="Where to write the splits"
    )
    parser.add_argument(
        "--local-path",
        type=Path,
        default=None,
        help="Load from a local dataset directory instead of Hugging Face",
    )
    parser.add_argument(
        "--val-fraction", type=float, default=0.10, help="Fraction of train used for validation"
    )
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    try:
        from datasets import load_dataset
    except ImportError:
        print(
            "The `datasets` package is required. Install with: pip install -r ml/requirements.txt",
            file=sys.stderr,
        )
        return 1

    if args.local_path is not None:
        if not args.local_path.exists():
            print(f"Local dataset path does not exist: {args.local_path}", file=sys.stderr)
            return 1
        print(f"Loading dataset from {args.local_path}")
        dataset = load_dataset(str(args.local_path))
    else:
        print(f"Loading {DATASET_NAME} from Hugging Face")
        dataset = load_dataset(DATASET_NAME)

    names = _label_names(dataset)
    print(f"Intents: {len(names)}")

    train_rows = _rows(dataset["train"], names)
    val_rows: list[dict[str, object]]
    test_rows = _rows(dataset["test"], names)

    train_rows, val_rows = _stratified_split(
        train_rows, fraction=args.val_fraction, seed=args.seed
    )

    _write_jsonl(args.output_dir / "train.jsonl", train_rows)
    _write_jsonl(args.output_dir / "validation.jsonl", val_rows)
    _write_jsonl(args.output_dir / "test.jsonl", test_rows)

    with (args.output_dir / "labels.json").open("w", encoding="utf-8") as handle:
        json.dump({"labels": names, "source": DATASET_NAME}, handle, indent=2)

    print(f"  train       {len(train_rows):>6} examples")
    print(f"  validation  {len(val_rows):>6} examples")
    print(f"  test        {len(test_rows):>6} examples")
    print(f"  written to  {args.output_dir}")

    smallest = Counter(str(row["label"]) for row in train_rows).most_common()[-3:]
    print(f"  rarest intents in train: {smallest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
