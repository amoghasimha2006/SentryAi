"""
Import an externally trained SentryAI .joblib model bundle (e.g., from Google Colab)
into the local SentryAI database and activate it.

Usage:
  python scripts/import_colab_model.py --bundle path/to/lgbm_colab.joblib
"""
from __future__ import annotations

import argparse
from pathlib import Path
import shutil
import sys
from uuid import uuid4

import joblib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.core.config import get_settings  # noqa: E402
from app.db.init_db import init_database  # noqa: E402
from app.db.models import ModelVersion  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Import an external .joblib model bundle into SentryAI.")
    parser.add_argument("--bundle", required=True, help="Path to .joblib model bundle")
    parser.add_argument("--no-activate", action="store_true", help="Do not set as active model immediately")
    args = parser.parse_args()

    src = Path(args.bundle).resolve()
    if not src.exists():
        raise FileNotFoundError(f"Bundle not found: {src}")

    bundle = joblib.load(src)
    if "pipeline" not in bundle or "selected_features" not in bundle:
        raise ValueError("Invalid SentryAI bundle: missing 'pipeline' or 'selected_features'.")

    settings = get_settings()
    settings.ensure_directories()
    dest = Path(settings.ARTIFACTS_DIR) / f"colab_{uuid4().hex[:6]}_{src.name}"
    shutil.copy2(src, dest)

    algo = str(bundle.get("algorithm", "lightgbm"))
    vtag = f"{algo}_colab_{uuid4().hex[:6]}"

    db = SessionLocal()
    try:
        init_database(db)
        activate = not args.no_activate
        if activate:
            db.query(ModelVersion).update({"is_active": False}, synchronize_session=False)

        mv = ModelVersion(
            name=f"Colab {algo.upper()} ({vtag})",
            algorithm=algo,
            version_tag=vtag,
            artifact_path=str(dest),
            is_active=activate,
            status="trained",
            selected_features_json=list(bundle.get("selected_features", [])),
            feature_importance_json=list(bundle.get("feature_importance", [])),
            global_shap_json=list(bundle.get("global_shap", [])),
            metrics_json=dict(bundle.get("metrics", {})),
            validation_strategy=str(bundle.get("validation_strategy", "Imported from Google Colab")),
            prediction_horizon_days=int(bundle.get("prediction_horizon_days", 14)),
        )
        db.add(mv)
        db.commit()
        print(f"Imported model '{mv.name}' (active={mv.is_active}) -> {dest}")
    finally:
        db.close()


if __name__ == "__main__":
    main()
