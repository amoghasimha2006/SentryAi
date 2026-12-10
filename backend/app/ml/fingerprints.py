from __future__ import annotations

import hashlib
from importlib.metadata import version
import json
from pathlib import Path

import pandas as pd
import numpy as np

PIPELINE_VERSION = "sentry-hdd-v2-future-window-grouped-rolling"


def file_digest(path: str | Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        while block := source.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


def payload_digest(payload) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _plain_csv_digest(path: Path, digest, block_size: int = 4 * 1024 * 1024):
    """Hash simple rectangular ASCII CSV as the exact v1 pandas CSV serialization."""
    candidate = digest.copy()
    with path.open("rb") as source:
        header = source.readline(64 * 1024)
        if not header.endswith(b"\n") or not header.isascii() or any(c in header for c in (b'"', b'\x00')):
            return None
        header = header.removesuffix(b"\n").removesuffix(b"\r")
        columns = header.split(b",")
        width = len(columns)
        if b"\r" in header or width < 2 or any(not name for name in columns) or len(set(columns)) != width:
            return None
        candidate.update(header + b"\n")
        while block := source.read(block_size):
            if not block.endswith(b"\n"):
                tail = source.readline(64 * 1024)
                if len(tail) == 64 * 1024 and not tail.endswith(b"\n"):
                    return None
                block += tail
            if not block.isascii() or b'"' in block or b"\x00" in block:
                return None
            block = block.replace(b"\r\n", b"\n")
            if b"\r" in block:
                return None
            if not block.endswith(b"\n"):
                block += b"\n"
            chars = np.frombuffer(block, dtype=np.uint8)
            delimiters = np.flatnonzero((chars == ord(",")) | (chars == ord("\n")))
            if len(delimiters) != block.count(b"\n") * width or np.any(chars[delimiters[width - 1::width]] != ord("\n")):
                return None
            candidate.update(block)
    return candidate


def dataset_digest(paths: list[str], selected_sheet: str | None) -> str:
    """Hash ordered parsed string cells, including the header and each file boundary."""
    digest = hashlib.sha256(b"sentry-tabular-v1\n")
    for path in paths:
        suffix = Path(path).suffix.casefold()
        if suffix == ".csv":
            fast = _plain_csv_digest(Path(path), digest)
            if fast is not None:
                digest = fast
                digest.update(b"\x00file-end\x00")
                continue
        if suffix in {".xlsx", ".xls"}:
            batches = [pd.read_excel(path, sheet_name=selected_sheet or 0, dtype=str, keep_default_na=False)]
        else:
            batches = pd.read_csv(path, chunksize=20_000, dtype=str, keep_default_na=False)
        header = True
        for batch in batches:
            # Paths and filenames are deliberately absent. Quoting makes row/cell boundaries unambiguous.
            digest.update(batch.to_csv(index=False, header=header, lineterminator="\n").encode("utf-8"))
            header = False
        digest.update(b"\x00file-end\x00")
    return digest.hexdigest()


def training_digest(dataset_fingerprint: str, settings: dict, processing_config: dict, features: list[str]) -> str:
    return payload_digest({
        "dataset": dataset_fingerprint,
        "pipeline": PIPELINE_VERSION,
        "libraries": {name: version(name) for name in ("joblib", "scikit-learn", "lightgbm", "pandas")},
        "training": settings,
        "preprocessing": processing_config,
        "features": features,
        "algorithms": ["lightgbm", "random_forest"],
        "seed": 42,
    })
