# SentryAI – Intelligent AI-Powered Predictive Maintenance Platform

SentryAI is a full-stack predictive maintenance system for Hard Disk Drives (HDDs) built on historical Backblaze SMART telemetry datasets. It combines automated data preprocessing, leakage-free drive-aware chronological validation, LightGBM & Random Forest training, SHAP explainability, deduplicated alerting, maintenance recommendations, and an enterprise dark-mode React dashboard.

> **Transparency Notice:** SentryAI estimates failure risk from uploaded historical Backblaze-format CSV datasets. It does **not** monitor live physical hardware unless live telemetry ingestion is integrated, and a predicted failure probability is a risk indicator—not a guaranteed failure date.

---

## Architecture

- **Frontend (`frontend/`)**: React 18, TypeScript, Vite, Tailwind CSS, Recharts, Lucide React
- **Backend (`backend/`)**: FastAPI, SQLAlchemy 2.x, Pydantic v2, JWT + bcrypt Authentication
- **ML Pipeline (`backend/app/ml/`)**: Pandas, NumPy, Scikit-learn, LightGBM, SHAP (`TreeExplainer`), Joblib
- **Database**: SQLite (zero-config local dev) or PostgreSQL 16 (production / Docker Compose)

---

## Quick Start (Local Development)

### 1. Backend Setup
```powershell
cd backend
pip install -r requirements.txt
```
Create a `.env` file in the project root by copying `.env.example` (optional—defaults work out of the box with SQLite).

Start the FastAPI server:
```powershell
$env:PYTHONPATH = "backend"
python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```
API docs are available at `http://127.0.0.1:8000/docs`.

### 2. Frontend Setup
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173` in your browser.
*(On Windows, you can also run `.\start_dev.ps1` from the project root to launch both servers.)*

---

## Beginner-Friendly Workflow (UI or CLI)

### Option A: Using the Web Dashboard
1. **Register** an account on `/register` (the first registered user receives `admin` role).
2. Go to **Dataset Management** and upload one or more Backblaze CSV files (or click **Load Backblaze-Schema Sample CSV** to explore immediately).
3. Click **Run Preprocessing** to clean, deduplicate, impute causally, engineer lag features, and inspect the preprocessing report.
4. Go to **Model Training**, select the preprocessed dataset, and click **Train LightGBM + Random Forest**.
5. Explore **Overview**, **HDD Monitoring**, **Failure Predictions**, **Model Performance** (ROC, PR, Confusion Matrix, Global SHAP), **Alerts & Notifications**, and **Maintenance Recommendations**.

### Option B: One-Command Local ML Pipeline (CLI)
Run preprocessing, model training, evaluation, and drive scoring in one command:
```powershell
# Using built-in Backblaze-schema sample CSV:
python scripts/run_pipeline.py --sample

# Using your own Backblaze CSV file(s):
python scripts/run_pipeline.py --input path\to\2024-01-01.csv path\to\2024-01-02.csv
```

### Option C: Optional Google Colab Workflow (For Very Large Datasets)
1. Open `scripts/colab_training_template.ipynb` in Google Colab.
2. Train on large Backblaze CSVs and download `sentryai_colab_lgbm.joblib`.
3. Import it into SentryAI via **Model Training -> Import Colab .joblib** or:
   ```powershell
   python scripts/import_colab_model.py --bundle path\to\sentryai_colab_lgbm.joblib
   ```

---

## Docker Production Deployment (PostgreSQL + Backend + Frontend)

```bash
cp .env.example .env
# Edit .env and set a strong SECRET_KEY and POSTGRES_PASSWORD
docker compose up --build -d
```
Access the app at `http://localhost:3000`.

---

## Running Automated Tests

```powershell
$env:PYTHONPATH = "backend"
python -m pytest backend/tests -v
```
