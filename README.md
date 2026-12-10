# SentryAI – Intelligent AI-Powered Predictive Maintenance Platform

SentryAI is a full-stack predictive maintenance project for hard disk drives using historical Backblaze SMART telemetry. It combines drive-disjoint evaluation, LightGBM and Random Forest training, SHAP explanations, deduplicated alerts, and maintenance recommendations in a React dashboard.

SentryAI replays uploaded historical telemetry. Its model scores are uncalibrated risk indicators.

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
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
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
3. Click **Preprocess** to prepare the telemetry and review its quality report. Chronologically ordered inputs support causal SMART changes and rolling averages.
4. Go to **Training**, select the preprocessed dataset, and click **Train LightGBM + Random Forest**. Repeating compatible training loads the saved run. Use **Force retrain** to create a new one.
5. Explore **Overview**, **HDD Monitoring**, **Failure Predictions**, **Model Performance** (ROC, PR, Confusion Matrix, Global SHAP), **Alerts & Notifications**, and **Maintenance Recommendations**.

### Option B: One-Command Local ML Pipeline (CLI)
Run preprocessing, model training, evaluation, and drive scoring in one command:
```powershell
# Using built-in Backblaze-schema sample CSV:
python scripts/run_pipeline.py --sample

# Using your own Backblaze CSV file(s):
python scripts/run_pipeline.py --input path\to\2024-01-01.csv path\to\2024-01-02.csv
```

The CLI workflow prepares a fresh run. Use the web dashboard to reuse cached runs and restore historical comparisons.

See the [demo walkthrough](DEMO_GUIDE.md), [evaluation report](ML_EVALUATION_REPORT.md), and [dataset and cache architecture](DATASET_AND_CACHE_ARCHITECTURE.md).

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
python -m pip install xlwt
python -m pytest backend/tests -v
```
