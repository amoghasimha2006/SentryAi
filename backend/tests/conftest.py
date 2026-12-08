import os
from pathlib import Path
import tempfile

# Isolate all pytest runs from the user's real backend/data/sentryai.db before any app.* imports
_TEST_TMP_DIR = Path(tempfile.mkdtemp(prefix="sentryai_pytest_"))
(_TEST_TMP_DIR / "data" / "uploads").mkdir(parents=True, exist_ok=True)
(_TEST_TMP_DIR / "data" / "processed").mkdir(parents=True, exist_ok=True)
(_TEST_TMP_DIR / "artifacts").mkdir(parents=True, exist_ok=True)

os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_TMP_DIR / 'pytest_sentryai.db').as_posix()}"
os.environ["DATA_DIR"] = str(_TEST_TMP_DIR / "data")
os.environ["UPLOAD_DIR"] = str(_TEST_TMP_DIR / "data" / "uploads")
os.environ["PROCESSED_DIR"] = str(_TEST_TMP_DIR / "data" / "processed")
os.environ["ARTIFACTS_DIR"] = str(_TEST_TMP_DIR / "artifacts")
os.environ["APP_ENV"] = "development"
