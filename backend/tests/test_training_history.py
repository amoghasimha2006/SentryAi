import asyncio
from pathlib import Path

import httpx
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

from app.ml.sample_data import generate_backblaze_sample_csv


def test_dataset_scopes_cache_and_training_history(tmp_path, monkeypatch):
    from app.api.v1 import models as models_api
    from app.db.init_db import init_database
    from app.db.models import ModelVersion
    from app.db.session import SessionLocal
    from app.main import app

    with SessionLocal() as db:
        init_database(db)

    starts = []
    real_start = models_api.start_training_background

    def track_start(run_id, user_id):
        starts.append(run_id)
        real_start(run_id, user_id)

    monkeypatch.setattr(models_api, "start_training_background", track_start)
    data_a = Path(generate_backblaze_sample_csv(str(tmp_path / "a.csv"), 36, 32, 8, 123, 4)).read_bytes()
    different = pd.read_csv(Path(generate_backblaze_sample_csv(str(tmp_path / "b.csv"), 36, 33, 9, 456)))
    different["model"] = "B-test-model"
    data_b = different.to_csv(index=False).encode()
    different["failure"] = 0
    data_single_class = different.to_csv(index=False).encode()

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test/api/v1/") as client:
            auth = await client.post("auth/register", json={
                "full_name": "Dataset Scope Tester", "email": "scopes@example.com", "password": "ScopePassword123!",
            })
            assert auth.status_code == 201, auth.text
            client.headers["Authorization"] = f"Bearer {auth.json()['access_token']}"

            async def upload(name, content):
                return await client.post("datasets/upload", data={"name": name},
                                         files={"files": (name + ".csv", content, "text/csv")})

            async def wait(path, pending):
                for _ in range(200):
                    response = await client.get(path)
                    assert response.status_code == 200, response.text
                    result = response.json()
                    if result["status"] not in pending:
                        return result
                    await asyncio.sleep(0.15)
                raise AssertionError(f"Timed out waiting for {path}")

            async def prepare(dataset_id):
                response = await client.post(f"datasets/{dataset_id}/preprocess")
                assert response.status_code == 202, response.text
                processed = await wait(f"datasets/{dataset_id}", {"preprocessing"})
                assert processed["status"] == "preprocessed", processed

            def request_for(dataset_id, **config):
                return {"dataset_id": dataset_id, "lgbm_n_estimators": 50, "rf_n_estimators": 50, **config}

            async def finish(response):
                assert response.status_code == 202, response.text
                return await wait(f"models/training-runs/{response.json()['id']}", {"running", "queued"})

            first = await upload("Scope A", data_a)
            assert first.status_code == 201, first.text
            ds_a = first.json()["id"]
            await prepare(ds_a)
            request_a = request_for(ds_a)
            left, right = await asyncio.gather(client.post("models/train", json=request_a),
                                               client.post("models/train", json=request_a))
            run_a = await finish(left)
            assert right.status_code == 202, right.text
            assert right.json()["id"] == run_a["id"]
            assert run_a["status"] == "completed", run_a
            assert starts == [run_a["id"]]
            assert run_a["lgbm_model"] and run_a["rf_model"]
            for name in ("Scope A", "Scope A renamed"):
                duplicate = await upload(name, data_a)
                assert duplicate.json()["id"] == ds_a and duplicate.json()["reused_dataset"]
                cached = await client.post("models/train", json=request_a)
                assert cached.json()["cache_hit"] and cached.json()["id"] == run_a["id"]
            assert starts == [run_a["id"]]

            second = await upload("Scope B", data_b)
            assert second.status_code == 201, second.text
            ds_b = second.json()["id"]
            assert ds_a != ds_b
            await prepare(ds_b)
            dash_path = "dashboard/overview"
            assert (await client.get(dash_path, params={"dataset_id": ds_b})).json()["active_model"] is None
            run_b = await finish(await client.post("models/train", json=request_for(ds_b)))
            assert run_b["status"] == "completed", run_b
            for dataset, run in ((ds_a, run_a), (ds_b, run_b), (ds_a, run_a)):
                scope = {"dataset_id": dataset, "training_run_id": run["id"], "model_version_id": run["rf_model"]["id"]}
                overview = (await client.get(dash_path, params=scope)).json()
                assert overview["active_model"]["id"] == run["rf_model"]["id"]
                assert overview["active_model"]["metrics"] == run["rf_model"]["metrics_json"]
                predictions = (await client.get("predictions", params=scope)).json()
                assert predictions and all(row["dataset_id"] == dataset for row in predictions)
                assert all(row["model_version_id"] == run["rf_model"]["id"] for row in predictions)
                assert all(row["top_contributing_features"] for row in predictions)
                details = await client.get(f"drives/{predictions[0]['serial_number']}", params=scope)
                assert details.status_code == 200, details.text
                assert details.json()["drive"]["model"] == predictions[0]["model"]
                assert (await client.get("drives", params=scope)).json()["total"] == 36
            assert (await client.get(dash_path, params={"dataset_id": ds_b, "training_run_id": run_a["id"]})).status_code == 404
            page = (await client.get(f"datasets/{ds_a}/preview?offset=5&limit=5")).json()
            assert page["offset"] == 5 and page["has_more"] and page["rows"][0]["date"] == "2024-01-06"

            scope_a = {"dataset_id": ds_a, "training_run_id": run_a["id"]}
            alerts = (await client.get("alerts", params=scope_a)).json()
            alert_id = alerts[0]["id"]
            resolved = await client.patch(f"alerts/{alert_id}", json={"status": "resolved", "resolution_note": "Retained note"})
            assert resolved.status_code == 200, resolved.text
            # Reopen database connections as on startup, with all app state persisted to SQLite.
            from app.db.session import engine
            engine.dispose()
            with SessionLocal() as db:
                init_database(db)
            cached = await client.post("models/train", json=request_a)
            assert cached.json()["cache_hit"], cached.text
            reopened = (await client.get("alerts", params=scope_a)).json()
            assert len(reopened) == len(alerts)
            assert next(a for a in reopened if a["id"] == alert_id)["resolution_note"] == "Retained note"

            bad = await upload("Invalid scope", b"date,serial_number\n2024-01-01,X\n")
            assert bad.status_code == 400 and bad.json()["detail"]["code"] == "DATASET_VALIDATION_FAILED"
            invalid_id = bad.json()["detail"]["dataset_id"]
            assert (await client.get(f"datasets/{invalid_id}")).json()["status"] == "failed"

            single = (await upload("Single class", data_single_class)).json()["id"]
            await prepare(single)
            failed = await finish(await client.post("models/train", json=request_for(single)))
            assert failed["status"] == "failed" and "No positive" in failed["error_message"]
            assert (await client.get(dash_path, params={"dataset_id": single})).json()["model_comparison"] is None

            short = await finish(await client.post("models/train", json=request_for(ds_a, prediction_horizon_days=7)))
            assert short["id"] != run_a["id"] and short["lgbm_model"]["prediction_horizon_days"] == 7
            forced = await finish(await client.post("models/train", json=request_for(ds_a, force_retrain=True)))
            assert forced["id"] not in {short["id"], run_a["id"]}
            assert (await client.get("models/training-runs", params=scope_a)).json()[-1]["id"] == run_a["id"]

            with SessionLocal() as db:
                model = db.get(ModelVersion, forced["rf_model"]["id"])
                Path(model.artifact_path).write_bytes(b"corrupt fixture")
            failed_cache = await client.post("models/train", json=request_a)
            assert failed_cache.status_code == 409
            assert failed_cache.json()["detail"]["code"] == "CACHE_ARTIFACT_INVALID"

            def fail_rf(*args, **kwargs):
                raise RuntimeError("Random Forest fixture failure")

            monkeypatch.setattr(RandomForestClassifier, "fit", fail_rf)
            partial = await finish(await client.post("models/train", json=request_for(ds_a, force_retrain=True)))
            assert partial["status"] == "partially_failed"
            assert partial["lgbm_model"] and partial["rf_model"] is None
            assert any(error["algorithm"] == "random_forest" for error in partial["diagnostics"])

            historical = (await client.get(dash_path, params=scope_a)).json()
            assert (await client.post(f"datasets/{ds_a}/preprocess", json={"missing_strategy": "zero"})).status_code == 202
            updated = await wait(f"datasets/{ds_a}", {"preprocessing"})
            assert updated["latest_processing_run"]["id"] != run_a["processing_run_id"]
            restored = (await client.get(dash_path, params=scope_a)).json()
            assert restored["charts"]["failure_trends"] == historical["charts"]["failure_trends"]
            assert restored["kpis"]["latest_processing_date"] == historical["kpis"]["latest_processing_date"]

    asyncio.run(scenario())
