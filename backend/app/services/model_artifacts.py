import hmac
from pathlib import Path

from app.core.config import get_settings
from app.db.models import ModelVersion
from app.ml.fingerprints import file_digest


def verified_model_path(model: ModelVersion) -> Path:
    root = Path(get_settings().ARTIFACTS_DIR).resolve()
    expected = (root / f"{model.version_tag}.joblib").resolve()
    if (
        expected.parent != root
        or Path(model.artifact_path).name != expected.name
        or not model.artifact_checksum
        or not expected.is_file()
        or not hmac.compare_digest(file_digest(expected), model.artifact_checksum)
    ):
        raise ValueError("The saved model is missing, incompatible or damaged. Retrain this dataset to regenerate it.")
    return expected
