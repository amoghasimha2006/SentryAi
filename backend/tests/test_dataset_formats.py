import asyncio
import os
from pathlib import Path
import zipfile

import httpx
import joblib
import pandas as pd
from sklearn.dummy import DummyClassifier
from sklearn.pipeline import Pipeline
import xlwt

from app.ml.sample_data import generate_backblaze_sample_csv


def _write_xls_from_df(df: pd.DataFrame, out_path: Path) -> None:
    wb = xlwt.Workbook()
    ws = wb.add_sheet("DriveTelemetry")
    for col_idx, col_name in enumerate(df.columns):
        ws.write(0, col_idx, str(col_name))
    for row_idx, (_, row) in enumerate(df.iterrows(), start=1):
        for col_idx, col_name in enumerate(df.columns):
            val = row[col_name]
            if pd.isna(val):
                ws.write(row_idx, col_idx, "")
            elif isinstance(val, (int, float)):
                ws.write(row_idx, col_idx, float(val))
            else:
                ws.write(row_idx, col_idx, str(val))
    wb.save(str(out_path))


def test_multiformat_uploads_and_zip_security(tmp_path: Path):
    os.environ["DATABASE_URL"] = f"sqlite:///{(tmp_path / 'formats.db').as_posix()}"
    os.environ["DATA_DIR"] = str(tmp_path / "data")
    os.environ["UPLOAD_DIR"] = str(tmp_path / "data" / "uploads")
    os.environ["PROCESSED_DIR"] = str(tmp_path / "data" / "processed")
    os.environ["ARTIFACTS_DIR"] = str(tmp_path / "artifacts")
    os.environ["APP_ENV"] = "development"

    from app.core.config import get_settings
    get_settings.cache_clear()

    from app.db.init_db import init_database
    from app.db.session import SessionLocal
    from app.main import app

    db = SessionLocal()
    try:
        init_database(db)
    finally:
        db.close()

    # Generate sample Backblaze CSVs for testing
    csv1 = Path(generate_backblaze_sample_csv(str(tmp_path / "day1.csv"), num_drives=25, num_days=20, failure_drive_count=5, seed=1))
    csv2 = Path(generate_backblaze_sample_csv(str(tmp_path / "day2.csv"), num_drives=25, num_days=20, failure_drive_count=5, seed=2))
    df1 = pd.read_csv(csv1)

    # Create multi-sheet .xlsx
    xlsx_path = tmp_path / "backblaze_multi.xlsx"
    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        df1.head(40).to_excel(writer, sheet_name="Summary", index=False)
        df1.to_excel(writer, sheet_name="FullTelemetry", index=False)

    # Create legacy .xls
    xls_path = tmp_path / "backblaze_legacy.xls"
    _write_xls_from_df(df1.head(60), xls_path)

    # Create nested Backblaze-style ZIP with multiple folders & CSVs + __MACOSX noise
    bb_zip_path = tmp_path / "data_Q1_2024.zip"
    with zipfile.ZipFile(bb_zip_path, "w") as zf:
        zf.write(csv1, arcname="data_Q1_2024/2024-01-01.csv")
        zf.write(csv2, arcname="data_Q1_2024/nested/2024-01-02.csv")
        zf.writestr("__MACOSX/._2024-01-01.csv", b"junk")

    # Create corrupted ZIP
    corrupt_zip_path = tmp_path / "corrupt.zip"
    corrupt_zip_path.write_bytes(b"PK\x03\x04corrupted_bytes_not_a_valid_zip")

    # Create malicious Zip-Slip archive
    evil_zip_path = tmp_path / "evil_traversal.zip"
    with zipfile.ZipFile(evil_zip_path, "w") as zf:
        zf.writestr("../../outside.csv", "date,serial_number,failure\n2024-01-01,S1,0\n")

    # Create valid .joblib model bundle for TEST 9
    joblib_path = tmp_path / "pretrained_model.joblib"
    joblib.dump(
        {
            "pipeline": Pipeline([("classifier", DummyClassifier())]),
            "algorithm": "lightgbm",
            "selected_features": ["smart_5_raw", "smart_194_raw"],
            "metrics": {"accuracy": 0.9, "pr_auc": 0.8},
        },
        joblib_path,
    )

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            reg = await client.post(
                "/api/v1/auth/register",
                json={"full_name": "Format Tester", "email": "formats@example.com", "password": "StrongPassword123!"},
            )
            assert reg.status_code == 201
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # Reject .joblib on dataset upload
            rej = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Wrong Type"},
                files={"files": ("model.joblib", b"fake", "application/octet-stream")},
            )
            assert rej.status_code == 400
            assert "Upload Trained Model" in rej.json()["detail"]

            # TEST 10a: Reject corrupted ZIP with understandable error
            bad_zip = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Corrupt Zip"},
                files={"files": ("corrupt.zip", corrupt_zip_path.read_bytes(), "application/zip")},
            )
            assert bad_zip.status_code == 400
            assert "valid zip" in bad_zip.json()["detail"].lower() or "validation failed" in bad_zip.json()["detail"].lower()

            # TEST 10b: Reject Zip-Slip path traversal
            evil = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Evil Zip"},
                files={"files": ("evil.zip", evil_zip_path.read_bytes(), "application/zip")},
            )
            assert evil.status_code == 400
            assert "traversal" in evil.json()["detail"].lower()

            # TEST 3: Upload normal CSV
            r_csv = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "CSV Dataset"},
                files={"files": ("day1.csv", csv1.read_bytes(), "text/csv")},
            )
            assert r_csv.status_code == 201
            assert r_csv.json()["source_format"] == "csv"
            assert r_csv.json()["inspection_summary_json"]["backblaze_detected"] is True

            # TEST 1: Upload multi-sheet XLSX & switch sheet
            r_xlsx = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Excel XLSX Dataset"},
                files={"files": ("backblaze_multi.xlsx", xlsx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
            )
            assert r_xlsx.status_code == 201
            xlsx_id = r_xlsx.json()["id"]
            assert r_xlsx.json()["sheet_names_json"] == ["Summary", "FullTelemetry"]
            sw = await client.post(
                f"/api/v1/datasets/{xlsx_id}/select-sheet",
                headers=headers,
                json={"sheet_name": "FullTelemetry"},
            )
            assert sw.status_code == 200
            assert sw.json()["row_count"] == len(df1)

            # TEST 2: Upload legacy XLS
            r_xls = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Excel XLS Dataset"},
                files={"files": ("backblaze_legacy.xls", xls_path.read_bytes(), "application/vnd.ms-excel")},
            )
            assert r_xls.status_code == 201
            assert r_xls.json()["source_format"] == "xls"
            assert r_xls.json()["row_count"] == 60
            xls_prev = await client.get(f"/api/v1/datasets/{r_xls.json()['id']}/preview?limit=5", headers=headers)
            assert xls_prev.status_code == 200
            assert len(xls_prev.json()["rows"]) == 5

            # TEST 4 & 6: Upload nested ZIP with multiple CSVs without manual extraction
            r_zip = await client.post(
                "/api/v1/datasets/upload",
                headers=headers,
                data={"name": "Backblaze ZIP Fleet"},
                files={"files": ("data_Q1_2024.zip", bb_zip_path.read_bytes(), "application/zip")},
            )
            assert r_zip.status_code == 201
            zip_data = r_zip.json()
            assert zip_data["source_format"] == "zip"
            assert zip_data["extracted_csv_count"] == 2
            assert len(zip_data["inspection_summary_json"]["extracted_filenames"]) == 2
            zip_id = zip_data["id"]

            # TEST 7 & 8: Preprocess extracted ZIP dataset & train ML models
            prep = await client.post(
                f"/api/v1/datasets/{zip_id}/preprocess",
                headers=headers,
                json={"missing_strategy": "causal_ffill", "drop_duplicates": True},
            )
            assert prep.status_code == 202
            for _ in range(40):
                ds_st = (await client.get(f"/api/v1/datasets/{zip_id}", headers=headers)).json()
                if ds_st["status"] in {"preprocessed", "failed"}:
                    break
                await asyncio.sleep(0.5)
            assert ds_st["status"] == "preprocessed", ds_st

            tr = await client.post(
                "/api/v1/models/train",
                headers=headers,
                json={"dataset_id": zip_id, "lgbm_n_estimators": 50, "rf_n_estimators": 50},
            )
            assert tr.status_code == 202
            tr_id = tr.json()["id"]
            for _ in range(60):
                tr_st = (await client.get(f"/api/v1/models/training-runs/{tr_id}", headers=headers)).json()
                if tr_st["status"] in {"completed", "failed"}:
                    break
                await asyncio.sleep(0.5)
            assert tr_st["status"] == "completed", tr_st

            # TEST 9: Verify .joblib model upload still works independently
            imp = await client.post(
                "/api/v1/models/import?activate=false",
                headers=headers,
                files={"file": ("pretrained_model.joblib", joblib_path.read_bytes(), "application/octet-stream")},
            )
            assert imp.status_code == 201
            assert imp.json()["algorithm"] == "lightgbm"

    asyncio.run(_run())
