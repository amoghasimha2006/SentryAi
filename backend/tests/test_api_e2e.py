import asyncio
import os

import httpx


def test_auth_and_full_workflow(tmp_path):
    os.environ["DATABASE_URL"] = f"sqlite:///{(tmp_path / 'test.db').as_posix()}"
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

    async def _run():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Health
            print("STEP 1: health", flush=True)
            r = await client.get("/health")
            assert r.status_code == 200
            assert r.json()["status"] == "healthy"

            # 2. Protected route rejected without token
            print("STEP 2: unauth", flush=True)
            unauth = await client.get("/api/v1/dashboard/overview")
            assert unauth.status_code == 401

            # 3. Register
            print("STEP 3: register", flush=True)
            reg = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Test Engineer",
                    "email": "test@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert reg.status_code == 201, reg.text
            headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}

            # Duplicate email rejected
            dup = await client.post(
                "/api/v1/auth/register",
                json={
                    "full_name": "Dup",
                    "email": "test@example.com",
                    "password": "StrongPassword123!",
                },
            )
            assert dup.status_code == 409

            # Login
            login = await client.post(
                "/api/v1/auth/login",
                json={"email": "test@example.com", "password": "StrongPassword123!", "remember_me": True},
            )
            assert login.status_code == 200

            # Forgot & Reset password
            fp = await client.post("/api/v1/auth/forgot-password", json={"email": "test@example.com"})
            assert fp.status_code == 200
            reset_tok = fp.json()["dev_reset_token"]
            assert reset_tok
            rp = await client.post(
                "/api/v1/auth/reset-password",
                json={"token": reset_tok, "new_password": "NewStrongPassword123!"},
            )
            assert rp.status_code == 200

            # Re-login with new password
            login2 = await client.post(
                "/api/v1/auth/login",
                json={"email": "test@example.com", "password": "NewStrongPassword123!"},
            )
            assert login2.status_code == 200
            headers = {"Authorization": f"Bearer {login2.json()['access_token']}"}

            # 4. Load sample Backblaze-schema dataset & preview
            print("STEP 4: load-sample", flush=True)
            ds_res = await client.post("/api/v1/datasets/load-sample", headers=headers)
            assert ds_res.status_code == 201
            ds_id = ds_res.json()["id"]

            prev = await client.get(f"/api/v1/datasets/{ds_id}/preview", headers=headers)
            assert prev.status_code == 200
            assert "serial_number" in prev.json()["columns"]

            # 5. Preprocess dataset & wait for completion
            print("STEP 5: preprocess", flush=True)
            prep_res = await client.post(f"/api/v1/datasets/{ds_id}/preprocess", headers=headers)
            assert prep_res.status_code == 202
            status_res = {}
            for _ in range(40):
                status_res = (await client.get(f"/api/v1/datasets/{ds_id}", headers=headers)).json()
                if status_res["status"] in {"preprocessed", "failed"}:
                    break
                await asyncio.sleep(0.5)
            assert status_res["status"] == "preprocessed", status_res

            # 6. Train LightGBM + Random Forest & wait for completion
            print("STEP 6: train", flush=True)
            tr_res = await client.post(
                "/api/v1/models/train",
                headers=headers,
                json={
                    "dataset_id": ds_id,
                    "prediction_horizon_days": 14,
                    "validation_split_ratio": 0.25,
                    "auto_activate_best": True,
                    "run_predictions_after": True,
                    "lgbm_n_estimators": 60,
                    "rf_n_estimators": 50,
                },
            )
            assert tr_res.status_code == 202
            tr_id = tr_res.json()["id"]
            tr_status = {}
            for _ in range(60):
                tr_status = (await client.get(f"/api/v1/models/training-runs/{tr_id}", headers=headers)).json()
                if tr_status["status"] in {"completed", "failed"}:
                    break
                await asyncio.sleep(0.5)
            assert tr_status["status"] == "completed", tr_status
            assert tr_status["lgbm_model"] is not None
            assert tr_status["rf_model"] is not None

            # 7. Dashboard, Drives, Predictions, Alerts, Recommendations, Settings
            print("STEP 7: dashboard & downstream", flush=True)
            dash = await client.get("/api/v1/dashboard/overview", headers=headers)
            assert dash.status_code == 200
            assert dash.json()["kpis"]["total_unique_drives"] == 120
            processed_records = status_res["latest_processing_run"]["total_records"]
            assert processed_records > 120
            assert dash.json()["kpis"]["total_records_analyzed"] == processed_records
            assert dash.json()["active_model"] is not None

            drives = await client.get("/api/v1/drives", headers=headers)
            assert drives.status_code == 200
            assert drives.json()["total"] == 120
            first_serial = drives.json()["items"][0]["serial_number"]

            detail = await client.get(f"/api/v1/drives/{first_serial}", headers=headers)
            assert detail.status_code == 200
            assert len(detail.json()["observations"]) > 0

            alerts = await client.get("/api/v1/alerts", headers=headers)
            assert alerts.status_code == 200
            if alerts.json():
                a_id = alerts.json()[0]["id"]
                res_alert = await client.patch(
                    f"/api/v1/alerts/{a_id}",
                    headers=headers,
                    json={"status": "resolved", "resolution_note": "Inspected and scheduled replacement"},
                )
                assert res_alert.status_code == 200
                assert res_alert.json()["status"] == "resolved"

            recs = await client.get("/api/v1/recommendations", headers=headers)
            assert recs.status_code == 200
            assert len(recs.json()) > 0

            upd_set = await client.put(
                "/api/v1/settings/risk-thresholds",
                headers=headers,
                json={"medium_min": 40.0, "high_min": 75.0, "prediction_horizon_days": 14},
            )
            assert upd_set.status_code == 200

    asyncio.run(_run())
