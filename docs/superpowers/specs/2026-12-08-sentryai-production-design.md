# SentryAI Production Transformation — Design Specification

**Date:** 2026-12-08  
**Status:** Approved (Final Technical Corrections Incorporated)  
**Target Environment:** Local-first modular monolith (~16 GB RAM, 95–96% C: drive utilization constraint) with PostgreSQL/server portability.

---

## 1. Executive Summary & Architectural Principles

SentryAI will be transformed from an AI-generated prototype into a scientifically rigorous, secure, local-first HDD predictive maintenance workbench. Rather than rewriting working foundations from scratch, this design preserves and strengthens the **streaming PyArrow/Parquet pipeline** and **drive-aware chronological cohort splitting**, while eliminating pickle deserialization RCE, window-censoring leakage (`drive_observed_days`), failure-day target leakage, precision loss from blanket `float32` casting, 2.44 GB of SQLite bloat, raw daemon-thread execution, and generic UI fragmentation.

### Hard Constraints & Non-Goals
- **Hardware & benchmark targets:** ~16 GB total host RAM and ~95–96% disk utilization on `C:`. Memory (`<= 4.5 GB` peak worker RSS), latency (`< 200 ms` single-drive history query), and storage estimates are **benchmark targets**, not guarantees—validated empirically in Milestone M6. Preflight disk checks run before every heavy operation.
- **Scientific integrity:**
  - Never train or score on observations where `failure == 1`; predict failure over the strictly future interval `(t, t + H]`.
  - Never present in-sample training predictions as validation/test performance.
  - Never resample Validation or Test distributions.
  - Never fabricate cold-start lag features or label right-censored drives as healthy.
  - Distinguish calibrated failure probability (`0–100%`) over `(t, t + H]` from operational risk category (`HIGH` / `MEDIUM` / `LOW` / `UNSCORABLE`).
- **Non-goals:** Microservices, Celery/Redis brokers, live physical `smartctl` daemon polling, SMTP email infrastructure, or retaining Random Forest solely for legacy copy.

---

## 2. Architecture & Module Boundaries

SentryAI remains a **modular monolith** with strict boundaries between framework-agnostic ML/telemetry core (`app/ml`, no FastAPI or SQLAlchemy dependencies so local workers and Google Colab execute identical logic), transactional persistence (`app/db`, `app/services`), isolated job worker (`app/worker.py`), admin CLI (`app/cli.py`), and REST API (`app/api/v1`).

```text
mini_project/
├── .env                               # Unified root config (loaded by backend & CLI)
├── data/                              # Unified root storage (migrated safely from backend/data/)
│   ├── sentryai.db                    # Operational metadata, fleets, alerts, runs (no raw SMART JSON)
│   ├── backups/                       # Pre-migration SQLite checkpoints & JSON inventory backups
│   ├── uploads/                       # Raw uploaded CSV/ZIP/XLSX sources
│   ├── telemetry/
│   │   ├── stores/<store_id>/         # Immutable versioned 32-bucket CRC32 Parquet stores
│   │   └── fleets/<fleet_id>/deltas/  # Fleet-specific incremental snapshot shards
│   ├── splits/                        # Compact Parquet split manifests (serial_number -> cohort)
│   └── simulations/                   # Optional detailed simulation Parquet artifacts
├── artifacts/models/<version_tag>/    # Zero-pickle sentryai_artifact_v2 bundles
├── backend/
│   ├── alembic/                       # Schema migrations (SQLite + PostgreSQL compatible)
│   └── app/
│       ├── core/                      # Config (PROJECT_ROOT), security, rate limiting, sanitized errors
│       ├── db/                        # SQLAlchemy 2.x models, session, batch_utils
│       ├── ml/                        # Framework-agnostic ML & Parquet engine (shared with Colab)
│       │   ├── ingestion.py           # Safe ZIP/CSV/XLSX reading, zip-bomb guards & schema union
│       │   ├── partitioning.py        # Deterministic CRC32 32-bucket sharding & versioned compaction
│       │   ├── features.py            # Per-attribute elapsed-day causal ffill, lags, rolling, precision-safe
│       │   ├── targets.py             # Strictly future (t, t+H] labels & right-censoring exclusion
│       │   ├── splitting.py           # Dual-mode (60/20/20 stratified cohort & multi-boundary OOT purge)
│       │   ├── calibration.py         # Val-Cal fitting, Val-Select selection & F2/budget thresholds
│       │   ├── training.py            # LightGBM + Logistic/SGD Baseline + Prevalence Baseline
│       │   ├── artifacts.py           # Strict RFC-8259 JSON + model.txt v2 bundle, checksum & checks
│       │   ├── verify_artifact.py     # Isolated subprocess smoke & integrity verifier
│       │   ├── predictor.py           # Zero-pickle inference, cross-schema & cold-start eligibility
│       │   └── explainability.py      # TreeExplainer SHAP (LGBM) + standardized log-odds (Linear)
│       ├── services/                  # Transactional DB orchestration (fleets, scoring, triage, sims)
│       ├── worker.py                  # Atomic-claim isolated subprocess worker with heartbeats
│       ├── cli.py                     # Bootstrap admin, reset-password, migrate, verify-artifact
│       └── api/v1/                    # FastAPI routers with Pydantic v2 contracts & RBAC
├── frontend/                          # React 18 + TypeScript + Vite (lazy routes, 3 workspace groups)
└── scripts/
    ├── colab_training_template.ipynb  # Runs identical app/ml pipeline & exports v2 ZIP bundle
    ├── migrate_v1_to_v2.py            # Resumable, idempotent, preflighted migration script
    └── run_pipeline.py                # CLI E2E pipeline runner
```

### Environment Reproducibility & Path Unification
- **Config root fix:** Resolve `PROJECT_ROOT = Path(__file__).resolve().parents[3]` (`<repo>/`) in `backend/app/core/config.py` so `.env`, `./data`, and `./artifacts` align across local dev, CLI scripts, and `docker-compose.yml`.
- **Clean dependency split:**
  - `backend/requirements.txt` (runtime): add missing `psutil>=6.0.0`, remove unused `matplotlib`/`seaborn` and legacy `xlrd`, and wire `alembic` migrations.
  - `backend/requirements-dev.txt`: `pytest>=8.3.0`, `httpx>=0.28.0`, `ruff>=0.8.0`.
- **Reproducible local `.venv`:** Document `.venv` creation and update `start_dev.ps1` to launch via `.venv\Scripts\python.exe` when present.

### Random Forest Removal Impact (Flagged Deliverables)
Removing Random Forest affects code, tests, and repo UI/docs (any external academic reports/slides maintained outside the repo should be updated to **LightGBM vs. Logistic Regression Baseline**):
- Docs/UI: [README.md](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/README.md), [AboutPage.tsx](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/frontend/src/pages/AboutPage.tsx), [OverviewPage.tsx](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/frontend/src/pages/OverviewPage.tsx), [TrainingPage.tsx](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/frontend/src/pages/TrainingPage.tsx), [PerformancePage.tsx](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/frontend/src/pages/PerformancePage.tsx)
- Backend/Scripts/Tests: `app/ml/training.py`, `app/ml/explainability.py`, `app/services/training_service.py`, `app/api/v1/models.py`, `app/api/v1/dashboard.py`, `app/db/models.py`, `scripts/run_pipeline.py`, `backend/tests/*`.

---

## 3. Database Schema & Relationships (SQLite + PostgreSQL Compatible)

SQLite/PostgreSQL stores operational metadata, immutable `TelemetryStore` versions, fleet inventory, scoring outputs, incident triage, jobs, and simulation summaries—**never raw `smart_observations` JSON history**.

```text
TelemetryStore (immutable v1..vN) <── Fleet (base_store_id + current_store_id)
TelemetryStore (immutable)        <── Dataset, SplitManifest, TrainingRun, SimulationRun
Fleet 1──* FleetDrive (unique fleet_id + serial_number)
Fleet 1──* ScoringRun 1──* Prediction (stores horizon_start_date & horizon_end_date)
Fleet 1──* Alert (workflow_status + drive_condition)
Fleet 1──* MaintenanceRecommendation (MEDIUM & HIGH risk, deduplicated)
Fleet 1──* FleetAuditLog (activations, rollbacks, threshold overrides, acks)
```

### Core Tables & Columns
1. **`users`**: `id`, `full_name`, `email` (unique), `hashed_password`, `role` (`admin` | `engineer`), `is_active`, `token_version` (int, default `1` — incremented on password reset/change/deactivation to revoke active access tokens immediately), `created_at`, `updated_at`, `last_login_at`.
2. **`refresh_tokens`**: `id`, `user_id` (FK CASCADE), `token_hash` (unique SHA-256), `remember_me`, `expires_at`, `revoked_at`, `created_at`.
3. **`telemetry_stores`** *(immutable versioned 32-bucket Parquet stores)*: `id`, `name`, `parent_store_id` (FK SET NULL nullable — tracks compacted lineage), `version_num` (int), `storage_root`, `bucket_count` (`32`), `hash_algorithm` (`"crc32"`), `feature_eng_version` (`"v2"`), `schema_columns_json` (names, exact dtypes `int64`/`float64`/`float32`/`string`, units), `date_range_start`, `date_range_end`, `row_count`, `unique_drives`, `is_immutable` (`True`), `created_at`. **Never mutated in place**; compaction writes a new `TelemetryStore` version `vN+1`.
4. **`fleets`**: `id`, `name` (unique), `description`, `base_telemetry_store_id` (FK RESTRICT), `current_telemetry_store_id` (FK RESTRICT), `delta_dir`, `delta_count` (int), `bucket_count` (`32`), `hash_algorithm` (`"crc32"`), `active_model_version_id` (FK SET NULL nullable), `threshold_override_json` (nullable `{medium_min, high_min, override_reason}`), `recency_window_days` (default `7`), `created_by`, `created_at`.
5. **`fleet_audit_logs`**: `id`, `fleet_id` (FK CASCADE), `action` (`activate_model` | `rollback_model` | `override_thresholds` | `reset_thresholds` | `compact_fleet`), `previous_model_version_id` (FK SET NULL), `new_model_version_id` (FK SET NULL), `details_json` (includes `external_metrics_acknowledged: bool`, threshold diff, reason), `actor_user_id` (FK SET NULL), `created_at`.
6. **`datasets`**: `id`, `fleet_id` (FK SET NULL nullable), `telemetry_store_id` (FK RESTRICT nullable), `name`, `description`, `purpose` (`model_dev` | `fleet_snapshot` | `external_eval`), `source_format`, `filenames_json`, `file_paths_json`, `raw_retained` (bool), `file_size_bytes`, `row_count`, `column_count`, `date_range_start`, `date_range_end`, `inspection_summary_json`, `status` (`uploaded` | `preprocessing` | `preprocessed` | `ingested` | `failed`), `error_summary`, `uploaded_by`, `created_at`, `updated_at`.
7. **`background_jobs`**: `id`, `job_type` (`preprocess` | `train` | `score` | `simulate` | `compact`), `status` (`queued` | `running` | `cancelling` | `cancelled` | `completed` | `failed`), `target_type`, `target_id`, `lock_key` (unique partial index/active lock preventing concurrent duplicate jobs), `worker_id` (UUID of claiming worker), `pid`, `heartbeat_at` (updated periodically by worker), `progress_pct`, `current_stage`, `cancel_requested` (bool), `peak_rss_mb`, `payload_json`, `error_summary`, `created_by`, `created_at`, `started_at`, `completed_at`.
8. **`dataset_processing_runs`**: `id`, `dataset_id` (FK CASCADE), `telemetry_store_id` (FK RESTRICT nullable), `job_id` (FK), `status`, `config_json`, `total_records`, `duplicate_records_removed`, `duplicate_conflicts`, `post_failure_records_removed`, `failure_day_rows_count`, `unique_drives`, `date_range_start`, `date_range_end`, `daily_summary_json`, `error_summary`, `started_at`, `completed_at`.
9. **`split_manifests`**: `id`, `dataset_id` (FK CASCADE), `telemetry_store_id` (FK RESTRICT — freezes exact immutable telemetry version), `name`, `mode` (`drive_disjoint` | `out_of_time` | `combined`), `random_seed`, `prediction_horizon_days`, `config_json`, `manifest_parquet_path`, `split_stats_json`, `created_by`, `created_at`.
10. **`model_versions`**: `id`, `name`, `algorithm` (`lightgbm` | `logistic_baseline`), `version_tag` (unique), `dataset_id` (FK SET NULL), `telemetry_store_id` (FK RESTRICT nullable), `split_manifest_id` (FK SET NULL), `training_run_id` (FK SET NULL), `artifact_dir`, `manifest_sha256`, `feature_schema_hash`, `feature_eng_version`, `prediction_horizon_days`, `origin` (`local` | `colab_import`), `technical_verified` (bool), `scientific_status` (`locally_verified` | `externally_reported_unverified`), `threshold_selection_status` (`satisfied` | `constraints_unsatisfied`), `metrics_json`, `calibration_json`, `threshold_json`, `reduced_schema_validation_json`, `global_explainability_json`, `created_by`, `created_at`.
11. **`training_runs`**: `id`, `dataset_id` (FK CASCADE), `telemetry_store_id` (FK RESTRICT), `split_manifest_id` (FK), `job_id` (FK), `status`, `config_json`, `lgbm_model_version_id`, `linear_model_version_id`, `prevalence_baseline_json`, `recommended_algorithm`, `comparison_summary_json`, `error_summary`, `started_by`, `started_at`, `completed_at`.
12. **`fleet_drives`**: `id`, `fleet_id` (FK CASCADE), `serial_number`, `model`, `capacity_bytes` (`BigInteger`), `datacenter`, `first_observed_date`, `last_observed_date`, `observed_failure` (bool), `failure_date`, `lifecycle_status` (`active` | `confirmed_failed` | `decommissioned`), `latest_dataset_id`, `updated_at`. Unique `(fleet_id, serial_number)`.
13. **`scoring_runs`**: `id`, `fleet_id` (FK CASCADE), `telemetry_store_id` (FK RESTRICT), `dataset_id` (FK SET NULL), `model_version_id` (FK), `job_id` (FK), `scored_as_of_date`, `recency_window_days`, `eligible_drives_count`, `excluded_failed_count`, `excluded_decommissioned_count`, `excluded_stale_count`, `unscorable_drives_count`, `cold_start_count`, `risk_counts_json`, `schema_compatibility_json`, `status`, `created_by`, `created_at`.
14. **`predictions`**: `id`, `scoring_run_id` (FK CASCADE), `fleet_id` (FK CASCADE), `drive_id` (FK CASCADE), `model_version_id` (FK CASCADE), `scored_as_of_date`, `latest_observation_date` (date `t`), `telemetry_age_days`, `horizon_start_date` (`t`, representing interval `(t, t+H]`), `horizon_end_date` (`t + H`), `scoring_status` (`scored` | `unscorable_missing_required` | `unscorable_insufficient_history`), `calibrated_probability` (nullable float), `risk_category` (`HIGH` | `MEDIUM` | `LOW` | `UNSCORABLE`), `prediction_horizon_days`, `history_days_available`, `is_cold_start`, `missing_features_count`, `missing_features_pct`, `top_features_json`, `explanation_text`, `is_latest`, `created_at`.
15. **`alerts`**: `id`, `fleet_id` (FK CASCADE), `drive_id` (FK CASCADE), `prediction_id` (FK SET NULL), `serial_number`, `calibrated_probability`, `risk_category` (`HIGH` only for incident alerts, or `MEDIUM`/`HIGH` tracking via recommendations), `top_attributes_json`, `recommended_action`, `workflow_status` (`active` | `acknowledged` | `resolved`), `drive_condition` (`elevated_risk` | `risk_decreased` | `confirmed_failure` | `stale_telemetry` | `decommissioned`), `condition_updated_at`, `escalation_count` (`1`), `reopened_at`, `fingerprint`, `generated_at`, `resolved_at`, `resolved_by`, `resolution_note`.
16. **`maintenance_recommendations`**: `id`, `fleet_id` (FK CASCADE), `drive_id` (FK CASCADE), `prediction_id` (FK SET NULL), `priority` (`critical` | `moderate`), `title`, `action_summary`, `rationale`, `triggered_attributes_json`, `status` (`open` | `in_progress` | `completed` | `dismissed`), `fingerprint` (deduplicates active/open `MEDIUM` & `HIGH` recommendations per drive+priority+triggers), `escalation_count`, `created_at`, `updated_at`. Generated **strictly for `HIGH` and `MEDIUM` risk drives**.
17. **`simulation_runs`**: `id`, `name`, `dataset_id` (FK SET NULL), `telemetry_store_id` (FK RESTRICT — frozen store version), `split_manifest_id` (FK SET NULL), `model_version_id` (FK CASCADE), `job_id` (FK), `sim_mode` (`retrospective_cohort` | `strict_out_of_time`), `start_date`, `end_date`, `prediction_horizon_days`, `thresholds_json`, `top_k_per_day`, `aggregate_metrics_json`, `detail_parquet_path` (nullable), `status`, `error_summary`, `created_by`, `started_at`, `completed_at`.
18. **`simulation_daily_summaries`**: `id`, `simulation_run_id` (FK CASCADE), `sim_date`, `eligible_drives`, `excluded_already_failed`, `censored_drives`, `unscorable_drives`, `high_risk_count`, `medium_risk_count`, `low_risk_count`, `new_alerts_count`, `actual_failures_in_horizon`, `caught_failures`, `missed_failures`, `top_flagged_json`, `lead_times_sample_json`.
19. **`system_settings`**: global defaults (`alert_budget_per_10k`, `default_recency_window_days`, `default_horizon_days`, `alert_policy`).

---

## 4. Parquet Storage, Immutability & Causal Feature Engineering

### Immutable TelemetryStores, Zero-Copy Linking & Compaction
- Preprocessing a `Dataset` produces an **immutable** `TelemetryStore` (`v1`) of 32 CRC32 buckets (`bucket_id = zlib.crc32(serial.encode("utf-8")) % 32`), strictly sorted by `(serial_number, date)`.
- **Zero-copy linking:** A `Fleet` can point `base_telemetry_store_id` and `current_telemetry_store_id` directly to an existing `TelemetryStore` without duplicating bytes.
- **Reference-safe compaction:** When a fleet accumulates `>= 5` incremental delta shards (or admin requests compaction):
  1. Disk preflight checks sufficient space for a **new** `TelemetryStore` (`vN+1`).
  2. Compaction merges `current_telemetry_store` + pending fleet deltas into a brand-new `data/telemetry/stores/<new_store_id>/` directory, verifies row counts and schema, and updates `fleet.current_telemetry_store_id` inside a DB transaction.
  3. **Immutable preservation:** Any earlier `TelemetryStore` referenced by `datasets`, `split_manifests`, `model_versions`, or `simulation_runs` is **never modified or deleted**. Only unreferenced intermediate fleet stores are eligible for cleanup after explicit verification.
- **Deletion protection:** `DELETE /datasets/{id}` or `DELETE /telemetry-stores/{id}` rejects (`409 Conflict`) if any `Fleet`, `SplitManifest`, `ModelVersion`, or `SimulationRun` still references the underlying `TelemetryStore`.

### Numeric Precision Validation & Schema Preservation
- **No blanket `float32` truncation:**
  - `capacity_bytes` is stored as **`int64`**.
  - `smart_9_raw` (Power-On Hours), `smart_241_raw` / `smart_242_raw` (Total LBAs Written/Read), `smart_1_raw`, `smart_7_raw`, and any raw counter exceeding safe `float32` exact integer representation (`max_abs > 16_777_216` or >7 significant digits) are stored as **`int64`/`float64`**, while bounded counters and temperatures (`smart_5_raw`, `smart_194_raw`, `*_normalized`, deltas/means within range) use `float32`.
- **Canonical Union Schema (No Per-Upload Zero-Variance Pruning):** Pass 1 builds the union of columns across **all** files in the upload (`superset_union_safe`) and never drops zero-variance columns during ingestion or fleet snapshot ingestion.

### Two-Pass Bucketed Pipeline & Strictly Causal Feature Rules
- **Pass 1 (Streaming shard):** Validates ZIPs (CRC, symlinks, `Path.is_relative_to`, entry count & uncompressed-size bomb limits), scans all file headers, computes summary stats, and shards sanitized rows into 32 staging buckets.
- **Pass 2 (Per-bucket, one at a time in ~250–450 MB RAM):**
  1. Sort by `(serial_number, date)`.
  2. **Deterministic cross-file deduplication:** On duplicate `(serial_number, date)`, select winner by: `(1) failure == 1 over 0`, `(2) highest count of non-null SMART attributes`, `(3) latest file/row index`. Track `duplicate_records_removed` and `duplicate_conflicts`.
  3. **Post-failure truncation:** Remove all observations strictly after a drive's first `failure == 1` date (`date > failure_date`). Keep `failure == 1` date in the Parquet record solely for target labeling & failure-date provenance, **never for predictive training or scoring**.
  4. **Raw missingness preservation BEFORE imputation:** For every raw SMART feature `c`, compute `c_raw_missing` (`bool` / `int8`) *before* any forward-fill so models and diagnostics distinguish genuinely measured values from forward-filled values.
  5. **Per-attribute elapsed-day bounded causal `ffill`:** For each individual column `c`, track `last_valid_obs_date[c]`. In `causal_ffill` mode, only forward-fill `c` at date `t` when `(t - last_valid_obs_date[c]).days <= max_ffill_gap_days` (default `3` calendar days)—**never** merely checking elapsed days since the previous row date (which could have been `NaN` for `c`).
  6. **Causal temporal features (`<= t` only; `drive_observed_days` removed permanently):**
     - Core sensors: `smart_5_raw`, `smart_187_raw`, `smart_188_raw`, `smart_197_raw`, `smart_198_raw`, `smart_194_raw`, `smart_1_raw`, `smart_9_raw`.
     - `*_delta_1d`: `(x_t - x_{t_prev}) / gap_days` when `1 <= (t - t_prev_valid).days <= 3`, else `NaN`.
     - `*_delta_7d`: `x_t - x_{t_prev_7d}` using most recent valid observation in `[t - 10d, t - 5d]`, else `NaN`.
     - `*_roll7_mean`, `*_roll7_max`: strictly `[t - 6d, t]` requiring `min_periods=2` valid values, else `NaN`.
     - **History metadata (excluded from model feature list):** `history_obs_count`, `days_since_prev_obs`, `is_cold_start` (`history_obs_count < 2` or no valid history in `[t - 7d, t]`). Continuous `history_obs_count` is never passed to trees to prevent archive-censoring leakage.
  7. Write atomic `.tmp` -> verify -> `replace`.

### Late-Arriving Observations & Incremental Fleet Updates
- Incoming fleet snapshot uploads route to touched buckets. For each touched bucket:
  - Identify earliest incoming date `t_min` per affected `serial_number`.
  - Read existing fleet store/deltas for that drive across `[t_min - 14d, max_existing_date]`, merge & deduplicate idempotently, and **recompute causal features for all observations of affected drives from `t_min` onward** (`date >= t_min`), overwriting/appending corrected delta records so late arrivals cleanly update downstream rolling/lag features!

---

## 5. ML Methodology, Evaluation & Probability Calibration

### Eligibility & Target Construction (`(t, t + H]`)
- **Identical Eligibility Across Training, Evaluation, Simulation & Scoring:** An observation `(s, t)` is eligible if and only if drive `s` has **not failed on or before `t`** (`failure == 0` and `(failure_date is None or t < failure_date)`). All `failure == 1` rows are excluded from supervised training, validation, test evaluation, simulation scoring, and operational scoring.
- **Strictly Future Target Interval `(t, t + H]`:** For eligible observation `(s, t)` with horizon $H$ (`prediction_horizon_days`, default `14`):
  - `confirmed_positive` (`y = 1`): drive fails (`failure == 1`) at $t_f$ with $t < t_f \le t + H$ (i.e., $1 \le (t_f - t).\text{days} \le H$).
  - `confirmed_negative` (`y = 0`): no failure in $(t, t + H]$ **and** `drive_last_observed_date >= t + H`.
  - `right_censored` (`y = None`): no failure observed and `drive_last_observed_date < t + H`.
- Supervised training, calibration, and label-based metric evaluation filter strictly to `y in {0, 1}`. Simulations and operational scoring score eligible `right_censored` rows while preserving their `censored/unknown` outcome status.

### Dual-Mode Splitting & Strict Multi-Boundary Purging
1. **Default — Drive-Disjoint Stratified Cohorts (`60% Train / 10% Val-Cal / 10% Val-Select / 20% Test`):**
   - Stratify unique drives by `(observed_failure, model, event_period_quartile)`, collapsing strata `< 5` drives cleanly with warnings.
   - Entire drive histories belong exclusively to one split; `Test` stays completely untouched until final evaluation.
2. **Advanced — Strict Out-of-Time & Combined Split:**
   - Supports explicit calendar cutoffs or multi-quarter dataset assignments.
   - **Strict H-day purging between every consecutive temporal partition:** `Train` ends at $T_1$; rows in $(T_1, T_1 + H]$ are purged before `Val-Cal` ($[T_1 + H + 1, T_2]$); purge $(T_2, T_2 + H]$ before `Val-Select` ($[T_2 + H + 1, T_3]$); purge $(T_3, T_3 + H]$ before `Test` ($\ge T_3 + H + 1$). Enforced automatically so no split's labels overlap the next split's window.
   - Explicitly separates *previously observed surviving drives* vs. *entirely unseen drives*, and flags insufficient positive drives (`< 10`) or positive observations (`< 30`).

### Explicit Reproducible Training, Calibration & Threshold Sequence
All hyperparameter tuning runs strictly inside `Train` (via drive-grouped internal CV or fixed config) — **never touching `Val-Select` or `Test`**:
1. **Step 1 — Fit Models on `Train`:**
   - Optional failure-preserving negative subsampling on `Train` *only* if `Train > max_training_rows` (recording natural vs. sampled priors). `Val-Cal`, `Val-Select`, and `Test` stay at natural prevalence.
   - Fit (a) **Prevalence Baseline** ($p_{\text{train}}$), (b) **Logistic / SGD Baseline** (Train-fitted `SimpleImputer(median)` + raw missingness indicators + `StandardScaler` + `OneHotEncoder`), and (c) **LightGBM** (native `NaN`, ordinal `model`; constant columns inside `Train` dropped from model feature list, not fleet Parquet).
2. **Step 2 — Fit Calibrators on `Val-Cal`:**
   - Fit Platt scaling (logistic regression on log-odds) and Isotonic regression on natural-prevalence `Val-Cal`.
3. **Step 3 — Select Model, Calibrator & Thresholds on `Val-Select`:**
   - Compare uncalibrated vs. Platt vs. Isotonic per model on `Val-Select` using PR-AUC, Brier score, and 10-bin ECE; pick winning calibrator and evaluate LightGBM vs. Logistic Baseline vs. Prevalence Baseline.
   - **Operating Threshold Derivation on `Val-Select`:**
     - Evaluate candidate probability thresholds across `Val-Select` calendar days (skipping days with `0` eligible drives in daily budget denominator).
     - `t_medium`: threshold maximizing observation-level $F_2$-score subject to:
       1. Mean/max daily combined (`MEDIUM + HIGH`) flagged rate across active days $\le$ configurable alert budget (`50 / 10,000` eligible drives/day = `0.5%` provisional default).
       2. **Non-triviality requirement:** `flagged_drives > 0` and `recall > 0` when `Val-Select` contains positives (preventing trivial zero-alert thresholds from succeeding).
     - `t_high`: threshold strictly $> t_{\text{medium}}$ maximizing $F_1$-score (or stricter sub-budget e.g. $\le 15 / 10,000$/day) with non-zero alerts & positives caught.
     - **Explicit Unsatisfiable Diagnostic:** If no threshold meets constraints, set `threshold_selection_status = "constraints_unsatisfied"`, record exact diagnostics, do **not** silently relax constraints, and **block automatic model activation** until an admin adjusts constraints or supplies explicit fleet threshold overrides.
4. **Step 4 — Freeze & Evaluate Once on Untouched `Test`:**
   - Lock model, calibrator, and thresholds (`t_medium`, `t_high`) and evaluate once on `Test`, reporting:
     - **Observation-level metrics:** `PR-AUC`, `ROC-AUC`, `Brier`, `ECE`, `Precision`, `Recall`, `F1`, `FAR`, `Confusion Matrix`, daily alert burden per 10k eligible drives.
     - **Unique-drive failure-event metrics (no double-counting):** Deduplicate each failing drive once; report `unique_failed_drives`, `caught_failed_drives` (flagged `HIGH` and `MEDIUM+HIGH` at least once within `(failure_date - H, failure_date)`), `missed_failed_drives`, `event_recall`, and **detection lead time** (`failure_date - first_qualifying_alert_date`, median / IQR / p90 days), plus binomial/bootstrap confidence intervals / sample-size uncertainty warnings when positives are small.

### Explainability
- LightGBM `TreeExplainer` SHAP + Logistic standardized log-odds (`w_i * z_i`), explicitly labeled as statistical model sensitivity, **not confirmed physical root cause**.

---

## 6. Secure Model Artifact Contracts & Cross-Schema Compatibility

Eliminate `pickle` and `joblib` across the entire repo (`0` occurrences).

### `sentryai_artifact_v2` Format (`.zip` or version directory)
- **Strict RFC-8259 JSON:** All JSON files (`manifest.json`, `preprocessor.json`, `calibrator.json`, `linear_model.json`) enforce `allow_nan=False` (missing values written as `null`, rejecting `NaN`/`Infinity` tokens).
- **`manifest.json` (`ArtifactManifestV2`):**
  - `format_version`: `"sentryai_artifact_v2"`, `algorithm`, `version_tag`, `created_at`, `origin` (`local` | `colab_import`), `library_versions`, `feature_eng_version`, `prediction_horizon_days`.
  - `feature_schema`: ordered `[{"name", "dtype", "unit", "transformation", "required": bool}]` + `feature_schema_hash`. Core telemetry (`model`, `smart_5_raw`, `smart_9_raw`, `smart_194_raw`, `smart_197_raw`, `smart_198_raw`) are `required: true`; optional SMART/lag columns are `required: false`.
  - `compatibility_policy`: `{"min_feature_overlap": 0.80, "max_drive_missing_ratio": 0.70, "reduced_schema_validated": bool}`.
  - `complexity_limits` & `checksums`: SHA-256 digests of bundle files (explicitly documented as **integrity verification, not trusted authorship**).
  - `verification_smoke_vectors`: >= 3 test rows (`normal`, `missing_nan_cold_start`, `edge_extreme_counters`) with expected uncalibrated & calibrated outputs (`atol=1e-4`) — explicitly treated as **technical compatibility checks, not scientific evidence**.
  - `reported_metrics`, `threshold_recommendation`, `threshold_selection_status`, `reduced_schema_validation_json`.
- **`preprocessor.json`**: `model_categories`, plus (for linear model) finite `numeric_medians`, `scaler_means`, `scaler_scales` (`> 0`), `missing_indicator_cols`.
- **`calibrator.json`**: validated finite parameters (`platt` `{coef, intercept}` or `isotonic` strictly monotonic `x_thresholds`/`y_thresholds` in `[0, 1]`).
- **Weights:** `model.txt` (`lgb.Booster.model_to_string()`) or `linear_model.json` (finite weights + intercept).

### Isolated Subprocess Import Gate & Cross-Schema Policy
- **Import Gate (`POST /models/import`, `admin` only):**
  1. Enforce archive size `<= 50 MB`, max ZIP entries `<= 20`, max expanded size `<= 100 MB`, no symlinks/Zip-Slip/extra files.
  2. Spawn **isolated resource-bounded subprocess** (`python -m app.ml.verify_artifact`, memory cap & timeout `<= 30s`) to parse strict JSON (`allow_nan=False`), validate Pydantic schemas, verify finite parameters & LightGBM tree/node complexity bounds (`max_trees <= 5000`, `max_leaves_per_tree <= 1024`), verify SHA-256 checksums, and reproduce `verification_smoke_vectors`.
  3. Set `technical_verified=True` and `scientific_status="externally_reported_unverified"`.
- **Activation Gate:** Requires `technical_verified=True` AND valid threshold config (`threshold_selection_status == "satisfied"` or admin-supplied fleet `threshold_override_json`), plus explicit `acknowledge_external_metrics=True` for unverified Colab imports (logged in `fleet_audit_logs`, triggering persistent UI warning banners).
- **Cross-Schema Compatibility Gate:** Verifies `feature_eng_version`, `prediction_horizon_days`, `required: true` features + units, dataset overlap `>= 80%`, and `reduced_schema_validated` (checked on masked held-out data). Individual drives missing required features or exceeding `70%` missingness are marked `UNSCORABLE` (`calibrated_probability = null`).

---

## 7. Operational Scoring, Stale Telemetry, Alert Lifecycle & APIs

### Stale Telemetry & Operational Eligibility (`POST /fleets/{id}/score`)
- **Eligible surviving drives as of `scored_as_of_date`:**
  - Exclude `confirmed_failed` (`failure_date <= scored_as_of_date`), `decommissioned`, and `stale` drives (`(scored_as_of_date - last_observed_date).days > recency_window_days`, default `7`).
  - Support both full-fleet dumps and partial snapshots without misclassifying absence from a partial upload as failure/decommissioning.
- **Correct Horizon Semantics:** A prediction computed from a drive's latest observation date $t$ (`latest_observation_date <= scored_as_of_date`) represents failure risk over **`(t, t + H]`**:
  - Persist and display `latest_observation_date` ($t$), `telemetry_age_days` ($\text{scored\_as\_of\_date} - t$), `horizon_start_date = t`, and `horizon_end_date = t + H`—never shifting the prediction window to start at `scored_as_of_date` or presenting old predictions as fresh measurements.

### Alert & Recommendation Deduplication Lifecycle
- **`alerts.workflow_status`** (`active` | `acknowledged` | `resolved`) decoupled from **`alerts.drive_condition`** (`elevated_risk` | `risk_decreased` | `confirmed_failure` | `stale_telemetry` | `decommissioned`):
  - `HIGH` on newer `latest_observation_date`: creates deduplicated `active` alert; if an existing alert was `resolved` and a strictly newer observation escalates back to `HIGH`, **reopens** (`workflow_status="active"`, `drive_condition="elevated_risk"`, `escalation_count += 1`, `reopened_at=now`), preserving resolution history.
  - Risk drops below `HIGH`: sets `drive_condition = "risk_decreased"` while retaining open incident for operator triage.
  - `failure=1` observed: sets `drive_condition = "confirmed_failure"`.
  - Telemetry exceeds `recency_window_days`: sets `drive_condition = "stale_telemetry"`.
- **`maintenance_recommendations` (`MEDIUM` & `HIGH` only):** Deduplicated by `(fleet_id, drive_id, priority)` across scoring runs—updating `rationale`/`triggered_attributes_json`/`prediction_id` on an existing `open`/`in_progress` ticket when unchanged or still elevated, dismissing stale `open` `MEDIUM` tickets if superseded by `HIGH` (or dropped to `LOW`), and only opening a fresh ticket after `completed`/`dismissed` if risk escalates on a newer observation date.

### API Contracts & Authorization (`/api/v1`)
All endpoints enforce strict Pydantic v2 contracts, paginated list envelopes (`items, total, page, page_size`), and sanitized error payloads:
- **Auth & Users:** `POST /auth/register` (**always assigns `role="engineer"`**; never creates `admin` publicly!), `POST /auth/login` (rate-limited), `POST /auth/refresh` (rotation), `POST /auth/logout` (DB revocation), `GET /auth/me`, `PUT /auth/me`, `POST /auth/change-password`.
- **Admin Users (`require_admin`):** `GET /admin/users`, `POST /admin/users/{id}/reset-password` (revokes all user `refresh_tokens` and increments `token_version`!), `PATCH /admin/users/{id}/role`.
- **System & Jobs:** `GET /system/health`, `GET /system/resources`, `GET /jobs`, `GET /jobs/{id}`, `POST /jobs/{id}/cancel` (`admin`).
- **Datasets & Splits (`admin` mutations):** `GET /datasets`, `POST /datasets/upload`, `POST /datasets/load-sample`, `GET /datasets/{id}`, `GET /datasets/{id}/preview`, `POST /datasets/{id}/select-sheet`, `POST /datasets/{id}/preprocess`, `DELETE /datasets/{id}` (`409` if referenced), `GET /datasets/{id}/splits`, `POST /datasets/{id}/splits`.
- **Fleets & Operations:**
  - `admin`: `POST /fleets`, `POST /fleets/{id}/snapshots`, `POST /fleets/{id}/compact`, `POST /fleets/{id}/activate-model/{model_id}`, `POST /fleets/{id}/rollback-model`, `PUT /fleets/{id}/thresholds`, `POST /fleets/{id}/score`, `PATCH /fleets/{id}/drives/{serial}/decommission`.
  - `engineer` + `admin`: `GET /fleets`, `GET /fleets/{id}`, `GET /fleets/{id}/overview`, `GET /fleets/{id}/drives`, `GET /fleets/{id}/drives/{serial}`, `GET /fleets/{id}/alerts`, `PATCH /fleets/{id}/alerts/{alert_id}`, `GET /fleets/{id}/recommendations`, `PATCH /fleets/{id}/recommendations/{rec_id}`.
- **Models & Simulations:** `POST /models/train` (`admin`), `GET /models/versions`, `GET /models/versions/{id}`, `POST /models/import` (`admin`), `POST /models/versions/{id}/evaluate` (`admin`), `GET /simulations`, `POST /simulations`, `GET /simulations/{id}`, `GET /simulations/{id}/days/{sim_date}`, `DELETE /simulations/{id}` (`admin`).
- **Settings:** `GET /settings`, `PUT /settings/default-thresholds` (`admin`), `PUT /settings/alert-policy` (`admin`).
- **Config & Token Security:** Bootstrap initial admin strictly via `python -m app.cli create-admin` or explicit `SEED_ADMIN_*` dev config; refuse boot in `APP_ENV=production` with placeholder `SECRET_KEY`; `access_token` (15–30 min) includes `token_version` validated against `users.token_version` so password resets/deactivations revoke sessions immediately.

---

## 8. Reliable Background Job Execution (`app/worker.py`)

- **Atomic Job Claiming & Worker Ownership:**
  - Web process inserts `BackgroundJob(status="queued")` with transactional `lock_key` protection (rejecting duplicate active jobs with `409 Conflict`) and launches/notifies `python -m app.worker`.
  - Worker claims atomically via `UPDATE background_jobs SET status='running', worker_id=:wid, pid=:pid, heartbeat_at=:now, started_at=:now WHERE id=:id AND status='queued'` checking `rowcount == 1`.
  - Worker updates `heartbeat_at` and `psutil` RSS (`peak_rss_mb`) every stage/bucket/day.
- **Restart Preservation & Stale Heartbeat Recovery:**
  - On FastAPI startup, **only** `running`/`cancelling` jobs whose `heartbeat_at` is stale (`> 60s` or dead worker) are marked `failed` and their `.tmp` staging files cleaned. Legitimate `queued` jobs are **preserved** and picked up by the worker scheduler!
- **Cross-Platform Safe Cancellation & Atomic Publishing:**
  - `POST /jobs/{id}/cancel` sets `cancel_requested=True, status='cancelling'`. Worker polls cooperatively between buckets/epochs/days, removes `.tmp` files, and exits cleanly (`SIGTERM` on POSIX / `CTRL_BREAK_EVENT` / `TerminateProcess` fallback on Windows only after grace timeout).
  - Partially written `.tmp` Parquet, artifact, or split files are never moved to final paths or linked in DB unless job completion succeeds atomically.

---

## 9. Historical Simulation (First-Class Backtesting)

- **As-Of Correctness (No Future Inventory Leakage):**
  - Reconstruct drive eligibility on simulation date $t$ strictly from telemetry `<= t` (a drive that fails at $t + 10$ or is decommissioned later is **still active and eligible on $t$**, and excluded only on dates $> t_{\text{failure}}$).
  - Freeze `telemetry_store_id` (`TelemetryStore`), `model_version`, `calibrator`, `thresholds`, and `horizon_days` on `SimulationRun`.
- **Single-Pass Causal Replay Execution:**
  - Stream the simulation cohort's buckets once over `[start_date, end_date]`, evaluating eligible rows `(s, t)` where `failure == 0` and `(failure_date is None or t < failure_date)`.
  - Track **observation-level** and **unique-drive event-level** metrics over **100% of eligible cohort rows** (never computed from `top_k_per_day` display snapshots!), tracking `caught_failures`, `missed_failures`, `censored_drives`, daily alert burden per 10k eligible drives (handling 0-eligible days cleanly), deduplicated simulation-local alerts (isolated from operational `alerts`), and first-alert **detection lead times**.
  - Explicitly label **`retrospective_cohort`** (shares calendar period with training) vs. **`strict_out_of_time`** (strictly post-training with H-day purge).
- **UI Experience (`/simulations`):** Mode/caveat banner, Play/Pause, `1x / 2x / 5x` speed, date scrubber, daily risk stack & alert burden, cumulative caught/missed failures, lead-time histogram, censored outcome counter, daily flagged-drive inspector, and simulation deletion.

---

## 10. Frontend Workflows & Design System

Consolidate 11 cluttered pages into **3 workspace groups / 7 focused pages** + **top context bar** (Active Fleet Selector, real `/system/health` indicator, persistent Background Job Drawer with cancel controls):
1. **Operations (`OPERATIONAL MONITORING` badge, Fleet-scoped):**
   - **Overview (`/`):** Surviving vs. historical failed drives, risk tiers, active verified model + persistent unverified-external-metrics banner if applicable, latest `scored_as_of_date` & telemetry age summary.
   - **Drive Explorer (`/drives`, `/drives/:serial`):** Debounced paginated table (surviving vs. historical failed tabs, `UNSCORABLE` & cold-start badges). Detail view shows `horizon_start_date` -> `horizon_end_date`, `telemetry_age_days`, Parquet-backed multi-day SMART trajectory, and SHAP/linear attributions (*"statistical feature sensitivity — not physical root cause"*).
   - **Triage Queue (`/triage`):** Unified Alerts (`workflow_status` + `drive_condition`) and `MEDIUM`/`HIGH` Maintenance Recommendations with resolution notes.
2. **Evaluation & Simulation (`EVALUATION / SIMULATION` badge):**
   - **Model Performance (`/performance`):** Version selector comparing LightGBM vs. Logistic Baseline vs. Prevalence Baseline on `Val-Select` and untouched `Test` (observation & unique-drive failure metrics, PR-AUC, ROC-AUC, Calibration Curve, Brier/ECE, lead-time/alert-burden, uncertainty warnings).
   - **Historical Simulation (`/simulations`):** Launch, scrub, play/pause, inspect daily flagged drives, and delete simulation artifacts.
3. **Data & Admin Lab (`admin`-gated mutations):**
   - **Datasets & Fleets (`/datasets`):** Separate Model-Dev Datasets and Fleets; RAM/disk preflight cards, Dual-Mode Split builder, zero-copy Fleet linking, snapshot uploads, manual compaction, dependency-checked delete (`409` handling).
   - **Models & Settings (`/models-settings`):** Training config, secure `sentryai_artifact_v2` `.zip` import, explicit activation with external-metrics acknowledgement & rollback, per-fleet threshold overrides with audit trail, admin user password resets, and Methodology reference.

### Code Quality Upgrades
- Semantic Tailwind design tokens replacing hardcoded hex strings; `React.lazy` route splitting; strict TypeScript interfaces (`0` `useState<any>`); React `ErrorBoundary`; explicit loading, empty, error, and insufficient-data states.

---

## 11. Non-Destructive, Resumable Data Migration Strategy (`backend/data/` -> `data/`)

1. **Quiesce Writers & Checkpoint SQLite:** Ensure no backend/worker process is running; open `backend/data/sentryai.db` briefly to execute `PRAGMA wal_checkpoint(TRUNCATE)` and verify clean `PRAGMA integrity_check`.
2. **Full Inventory & Disposition Manifest:** Scan and export `data/backups/migration_inventory.json` documenting exact counts & disposition of all legacy records:
   - **Migrated:** `users` (preserving existing admin/engineer accounts cleanly), `system_settings`, `datasets` (Dataset #1 sample + Dataset #2 `data_Q1_2024` metadata + file references).
   - **Archived (Read-only reference):** Legacy `model_versions` / `training_runs` / `dataset_processing_runs` (flagged `legacy_v1_drive_observed_days_incompatible` in backup/archive metadata; not used for v2 scoring).
   - **Intentionally Discarded ONLY After User Approval & Backup:** Bloated v1 `smart_observations` JSON rows (295k rows), uncalibrated v1 `predictions` (583k rows), v1 `maintenance_recommendations` (291k spam rows), and legacy `alerts` (868 rows).
3. **Resumable, Idempotent Execution & Disk Guard:**
   - Track checkpoint stages in `data/backups/migration_state.json`.
   - Preflight available disk space (`shutil.disk_usage`); **never delete existing data solely to create space**—if safe migration/backup headroom is unavailable, stop cleanly and report the exact GB required.
   - Move `backend/data/uploads/*` -> `data/uploads/*` via same-filesystem atomic rename (`0` byte duplication), verify file existence and byte sizes/SHA-256 against inventory, build `data/sentryai.db` via Alembic, verify DB foreign-key integrity (`PRAGMA foreign_key_check`), and **retain `data/backups/sentryai_v1.db.bak` (or original `backend/data/sentryai.db`) until explicit user confirmation**.

---

## 12. Phased Implementation Milestones & Acceptance Strategy

Implementation is structured into **7 independently verified milestones** (no milestone proceeds until its tests and verification checks pass):
- **M0 — Environment, Baseline Tests & Migration Safety:** Unified `PROJECT_ROOT`, `requirements.txt` + `requirements-dev.txt`, Alembic setup, CLI admin bootstrap, `migrate_v1_to_v2.py` dry-run/resumable test suite.
- **M1 — Ingestion, Versioned Parquet Stores, Causal Features & Future Targets:** ZIP bomb/precision-safe ingestion, 32-bucket immutable `TelemetryStore`, per-attribute gap-bounded `ffill`, raw missingness flags, late-arrival recomputation, `(t, t+H]` right-censoring targets, golden in-memory parity tests.
- **M2 — Scientifically Valid Training, Calibration, Evaluation & v2 Artifacts:** Dual-mode splitting with multi-boundary H-day purges, `Val-Cal` -> `Val-Select` F2/budget threshold optimization (with non-triviality & unsatisfiable check), LightGBM + Logistic + Prevalence baselines, unique-drive event & lead-time metrics, zero-pickle `sentryai_artifact_v2` + isolated subprocess verification.
- **M3 — Reliable Worker, Auth Hardening, Fleet Scoring & Triage:** Atomic-claim subprocess `app/worker.py` with heartbeats & cross-platform cancellation, RBAC (`register` always `engineer`), refresh token rotation & `token_version` revocation, operational eligibility & `horizon_start_date`/`horizon_end_date`, decoupled `alerts.workflow_status`/`drive_condition`, deduplicated `MEDIUM`/`HIGH` recommendations.
- **M4 — First-Class Historical Simulation:** As-of eligibility reconstruction, single-pass cohort replay, 100%-cohort observation & event metrics, simulation isolation from operational alerts, daily summary & deletion APIs.
- **M5 — Cohesive 7-Page Frontend Redesign & Integration:** Semantic tokens, lazy routes, `ErrorBoundary`, single-flight `401` refresh, Persistent Job Drawer, Fleet/Simulation context separation, and Vitest/RTL unit tests + production build.
- **M6 — Real Backblaze (`data_Q1_2024`) Benchmarks, Regression Suite & Docs:** Execute verified migration, benchmark 25.19M-row preprocessing/bucket count (`16`/`32`/`64`), peak RSS, single-drive Parquet query latency, 60/20/20 training/calibration/evaluation, 90-day retrospective simulation, Colab notebook parity test, and update `README.md` / `AboutPage.tsx`.

---

## 13. Summary of Builder Calls & Justifications

1. **Immutable `TelemetryStore` Versioning + Zero-Copy Linking:** Separating `telemetry_stores` from `datasets` and `fleets` (and producing a new `TelemetryStore` version on compaction rather than mutating in-place) avoids duplicating `data_Q1_2024` on disk while guaranteeing historical splits, models, and simulations remain 100% reproducible.
2. **Per-Fleet Model Activation (`fleets.active_model_version_id`):** Incompatible fleets (`Sample` vs `Q1 2024`) cannot share a single global active model; per-fleet activation + `fleet_audit_logs` cleanly supports rollback and external acknowledgement tracking.
3. **Validation Sub-Split (`Val-Cal 10%` / `Val-Select 10%`) with H-Day Out-of-Time Purging:** Isolates calibrator fitting from model/threshold selection and preserves untouched `Test` (20%), with mandatory `H`-day purge boundaries in out-of-time mode.
4. **Drop Legacy `.xls` (`xlrd`/`xlwt`):** Restricts ingestion to `.csv`, `.csv.gz`, `.xlsx`, and `.zip` to eliminate unmaintained binary Excel parsers.
5. **Alembic + CRC32 Partitioning:** Uses Alembic for SQLite/PostgreSQL schema parity and `zlib.crc32 % 32` for deterministic cross-platform Parquet bucketing.
6. **Admin Bootstrap via CLI / Env Config:** Eliminates the unauthenticated first-user-becomes-admin race on public `/auth/register`; `register` always creates `engineer`.
