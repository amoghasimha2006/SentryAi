import gzip
import hashlib
import zipfile

import numpy as np
import pandas as pd
import pytest

from app.ml.preprocessing import future_failure_labels
from app.ml.preprocessing import preprocess_backblaze_dataset
from app.ml.fingerprints import dataset_digest, file_digest
from app.ml.ingestion import extract_zip_safely, inspect_dataset_files
from app.ml.splitting import drive_aware_chronological_split
from app.ml.training import _evaluate_binary_classifier


def test_future_failure_labels_exclude_failure_day_and_censor_incomplete_followup():
    dates = pd.to_datetime(pd.Series(["2025-01-01"] * 5))
    failures = pd.to_datetime(pd.Series(["2025-01-15", "2025-01-01", None, None, "2025-01-16"]))
    last_seen = pd.to_datetime(pd.Series(["2025-01-15", "2025-01-01", "2025-01-14", "2025-01-15", "2025-01-16"]))
    labels = future_failure_labels(dates, failures, last_seen, 14)
    assert labels.fillna(-1).tolist() == [1, -1, -1, 0, 0]


def test_grouped_validation_rejects_a_single_failed_drive():
    frame = pd.DataFrame({
        "serial_number": ["A", "A", "B", "C"],
        "date": pd.date_range("2025-01-01", periods=4),
        "target_will_fail": [0, 1, 0, 0],
    })
    with pytest.raises(ValueError, match="distinct"):
        drive_aware_chronological_split(frame)


def test_metrics_report_majority_baseline_and_undefined_precision():
    metrics = _evaluate_binary_classifier(np.array([0, 0, 0, 1]), np.array([0.2, 0.1, 0.3, 0.4]))
    assert metrics["confusion_matrix"] == {"tn": 3, "fp": 0, "fn": 1, "tp": 0}
    assert metrics["majority_baseline_accuracy"] == 0.75
    assert metrics["balanced_accuracy"] == 0.5
    assert metrics["precision"] is None


def test_rolling_smart_features_are_causal_and_deduplicate_across_chunks(tmp_path):
    rows = pd.DataFrame({
        "date": ["2025-01-01", "2025-01-02", "2025-01-02", "2025-01-03"],
        "serial_number": ["01", "01", "01", "01"],
        "failure": [0, 0, 0, 0],
        "smart_5_raw": [1, 3, 90, 5],
    })
    source = tmp_path / "observations.csv"
    rows.to_csv(source, index=False)
    first = preprocess_backblaze_dataset([str(source)], str(tmp_path / "first.parquet"), chunk_size=2)
    assert first.report["duplicate_records"] == 1
    assert first.dataframe["serial_number"].tolist() == ["01", "01", "01"]
    assert first.dataframe["smart_5_raw_roll3_mean"].tolist() == [1, 2, 3]
    rows.loc[3, "smart_5_raw"] = 900
    rows.to_csv(source, index=False)
    second = preprocess_backblaze_dataset([str(source)], str(tmp_path / "second.parquet"), chunk_size=2)
    assert second.dataframe["smart_5_raw_roll3_mean"].iloc[:2].tolist() == [1, 2]


def test_canonical_identity_matches_equivalent_parsed_data_and_detects_changed_values(tmp_path):
    source = tmp_path / "original.csv"
    payload = b"date,serial_number,failure,smart_5_raw\n2025-01-01,01,0,12\n"
    source.write_bytes(payload)
    compressed = tmp_path / "unrelated-name.csv.gz"
    with gzip.open(compressed, "wb") as output:
        output.write(payload.replace(b"\n", b"\r\n"))
    assert file_digest(source) != file_digest(compressed)
    assert dataset_digest([str(source)], None) == dataset_digest([str(compressed)], None)
    with gzip.open(compressed, "wb") as output:
        output.write(payload.replace(b",12", b",13"))
    assert dataset_digest([str(source)], None) != dataset_digest([str(compressed)], None)


def test_plain_csv_streaming_fingerprint_preserves_canonical_digest(tmp_path):
    from app.ml.fingerprints import _plain_csv_digest

    source = tmp_path / "backblaze.csv"
    source.write_bytes(b"date,serial_number,failure\r\n2024-01-01,0002,0\r\n2024-01-02,0002,1")
    seed = hashlib.sha256(b"sentry-tabular-v1\n")
    fast = _plain_csv_digest(source, seed, block_size=19)
    assert fast is not None
    expected = seed.copy()
    expected.update(b"date,serial_number,failure\n2024-01-01,0002,0\n2024-01-02,0002,1\n")
    assert fast.digest() == expected.digest()
    for invalid in (
        b"a,b,c\n1,2\n",
        b'a,b,c\n1,"two",3\n',
        b"a,a,c\n1,2,3\n",
        b"a,b,c\n1,2,3\n\n",
    ):
        source.write_bytes(invalid)
        assert _plain_csv_digest(source, seed, block_size=19) is None


def test_inspection_caps_detailed_rows_but_counts_every_csv_record(tmp_path):
    first = tmp_path / "first.csv"
    first.write_text(
        "date,serial_number,failure,smart_5_raw\n"
        "2024-01-01,DRIVE-A,0,12\n"
        "2024-01-02,DRIVE-A,1,13\n"
        "2024-01-02,DRIVE-B,0,9\n"
        "2024-01-02,None,0,9\n",
        encoding="utf-8",
    )
    second = tmp_path / "second.csv"
    second.write_text(
        "date,serial_number,failure,smart_5_raw\n"
        "2024-01-03,DRIVE-B,unknown,5\n"
        "2024-01-03,DRIVE-C,1,6\n",
        encoding="utf-8",
    )

    report = inspect_dataset_files([str(first), str(second)], max_inspect_rows=1)

    assert report["inspected_sample_rows"] == 1
    assert report["row_count"] == 6
    assert report["unique_drives_count"] == 3
    assert report["failed_drives_count"] == 2
    assert report["failed_observations_count"] == 2


def test_zip_checks_all_members_before_writing_csvs(tmp_path):
    archive = tmp_path / "bad.zip"
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("first.csv", "date,serial_number,failure\n2024-01-01,A,0\n")
        output.writestr("../outside.csv", "bad")

    with pytest.raises(ValueError, match="illegal path traversal"):
        extract_zip_safely(archive, tmp_path / "extracted")

    assert not list((tmp_path / "extracted").rglob("*.csv"))
