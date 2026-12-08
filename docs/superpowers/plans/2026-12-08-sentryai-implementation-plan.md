# SentryAI Production Transformation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Transform SentryAI into a scientifically rigorous, secure, local-first HDD failure prediction and fleet monitoring platform across Milestones M0–M6, verified end-to-end on the 25.19M-row Backblaze Q1 2024 dataset within ~16 GB RAM and ~95–96% disk constraints.

**Architecture:** Modular monolith organized around a framework-agnostic ML/Parquet core (`backend/app/ml`, zero FastAPI/SQLAlchemy imports so local workers and Google Colab share identical feature, split, calibration, and `sentryai_artifact_v2` code), SQLite/PostgreSQL transactional state via Alembic (`backend/app/db`, `backend/app/services`), an atomic-claim subprocess job runner (`backend/app/worker.py`), FastAPI REST APIs (`backend/app/api/v1`), and a consolidated 3-group / 7-page React + TypeScript frontend (`frontend/src`).

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.x, Alembic, PyArrow, Pandas, NumPy, LightGBM, Scikit-learn, SHAP, PyJWT, bcrypt, psutil, React 18, TypeScript, Vite, Tailwind CSS, Recharts, Vitest, React Testing Library.

**Spec:** [2026-12-08-sentryai-production-design.md](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/docs/superpowers/specs/2026-12-08-sentryai-production-design.md)

---

## Global Constraints

- Exclude all observations with `failure == 1` from predictive training, validation, test evaluation, simulation scoring, and operational scoring; predict strictly over future interval `(t, t + H]` (`H = 14` days default).
- Never mutate an immutable `TelemetryStore` referenced by datasets, split manifests, models, or simulation runs; compaction always creates a new versioned `TelemetryStore`.
- Eliminate `pickle` and `joblib` deserialization completely (`0` runtime/script uses); enforce strict RFC-8259 JSON (`allow_nan=False`) and subprocess-isolated `sentryai_artifact_v2` verification (`<= 50 MB` zip, `<= 100 MB` expanded, `<= 20` entries, `<= 30s` timeout).
- Never expose `drive_observed_days` or continuous `history_obs_count` as ML features; bound causal `ffill` by elapsed calendar days since the last genuinely observed value of each individual column (`max_ffill_gap_days = 3`), and preserve `*_raw_missing` indicators prior to imputation.
- Preserve `int64` / `float64` precision for `capacity_bytes` and high-range raw SMART counters (`max_abs > 16_777_216`); never blindly downcast all numerics to `float32`.
- Keep `Val-Cal` (10%), `Val-Select` (10%), and `Test` (20%) untouched by training resampling; freeze thresholds before evaluating `Test`; reject trivial zero-alert thresholds (`flagged == 0` or `recall == 0` when positives exist).
- Enforce `MAX_CONCURRENT_JOBS=1` default for ~16 GB RAM host; run disk-space preflight checks before migration, preprocessing, compaction, training, and simulation; never delete legacy data solely to create space.
- Public `POST /api/v1/auth/register` must always assign `role="engineer"`; initial `admin` is provisioned only via `python -m app.cli create-admin` or explicit bootstrap config.
- Memory, latency, and storage targets (`<= 4.5 GB` worker RSS, `< 200 ms` single-drive Parquet query) are benchmark targets verified in M6, not guaranteed assertions.

## Review Focus

- **Per-attribute elapsed-day `ffill` boundary:** If `smart_5_raw` is valid at `t-4` and `NaN` on observed rows `t-3`, `t-2`, `t-1`, `t`, then at `t` elapsed gap is `4 > 3`, so `smart_5_raw` stays `NaN` and `smart_5_raw_raw_missing == 1` (pinned in Task 6).
- **Late-arriving snapshot feature invalidation:** Ingesting a late record at `t_late` when `t_late+1..t_late+10` already exist for a drive in a Fleet MUST recompute downstream `*_delta_*` and `*_roll7_*` for `date >= t_late` (pinned in Task 6 & Task 15).
- **Strict `(t, t+H]` boundary & right-censoring:** Failure on day `t` makes row `(s, t)` ineligible; failure on `t + H` makes `(s, t)` `confirmed_positive`; failure on `t + H + 1` with `d_last >= t + H` makes `(s, t)` `confirmed_negative`; `d_last < t + H` without failure makes `(s, t)` `right_censored` (pinned in Task 7).
- **Zero-eligible-drive days & trivial zero-alert thresholds:** Simulation/threshold evaluation with `eligible_drives == 0` days must not divide by zero, and a threshold flagging `0` drives when positives exist must produce `constraints_unsatisfied` (pinned in Task 9 & Task 16).
- **Non-standard JSON `NaN`/`Inf` rejection in artifact import:** An artifact containing bare `NaN` in `manifest.json` or `calibrator.json` must fail inside the isolated `verify_artifact` subprocess (pinned in Task 11).

---

## Milestone M0: Environment, Baseline Tests & Migration Safety

### Task 1 (M0.1): Environment Packaging, Path Unification & Bootstrap CLI

**Files:**
- Modify: `backend/requirements.txt`, `.env.example`, `start_dev.ps1`, `backend/app/core/config.py`, `backend/app/core/logging_config.py`
- Create: `backend/requirements-dev.txt`, `backend/app/core/errors.py`, `backend/app/cli.py`
- Test: `backend/tests/test_config_and_cli.py`

**Interfaces:**
- Produces: `PROJECT_ROOT: Path`, `Settings` (with `validate_runtime_security()`), `SanitizedAppError(code: str, message: str, status_code: int)`, CLI commands `create-admin`, `reset-password`, `check-resources` in `app.cli`.

- [ ] **Step 1: Write failing tests for config root resolution, prod secret check, and CLI admin bootstrap**

```python
def test_project_root_resolves_repo_and_rejects_prod_default_secret(tmp_path, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "change-this-to-a-long-random-hex-secret-before-deploying")
    from app.core.config import PROJECT_ROOT, Settings
    assert (PROJECT_ROOT / "backend").is_dir()
    with pytest.raises(ValueError, match="SECRET_KEY"):
        Settings().validate_runtime_security()
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_config_and_cli.py -v`
  Expected: FAIL (`ImportError` / missing `PROJECT_ROOT` or `validate_runtime_security`).

- [ ] **Step 3: Update dependencies, `.env.example`, `start_dev.ps1`, `config.py`, `errors.py`, and `cli.py`**
  - Update `backend/requirements.txt` (add `psutil>=6.0.0`, remove `matplotlib`, `seaborn`, `xlrd`, `pytest`, `httpx`).
  - Create `backend/requirements-dev.txt` (`pytest>=8.3.0`, `httpx>=0.28.0`, `ruff>=0.8.0`).
  - In `backend/app/core/config.py`: set `PROJECT_ROOT = Path(__file__).resolve().parents[3]`, default `DATA_DIR = str(PROJECT_ROOT / "data")`, `ARTIFACTS_DIR = str(PROJECT_ROOT / "artifacts" / "models")`, `MAX_CONCURRENT_JOBS: int = 1`, `MAX_ARTIFACT_ZIP_MB: int = 50`, `MAX_ARTIFACT_EXPANDED_MB: int = 100`, `ALERT_BUDGET_PER_10K: float = 50.0`, `DEFAULT_RECENCY_WINDOW_DAYS: int = 7`, load `PROJECT_ROOT / ".env"`, and implement `validate_runtime_security()`.
  - Create `backend/app/core/errors.py` defining `SanitizedAppError` and `sanitize_exception(exc: Exception) -> str` (logs full stack trace server-side, returns non-SQL user-safe message).
  - Create `backend/app/cli.py` with `argparse` subcommands `create-admin`, `reset-password`, and `check-resources`.

- [ ] **Step 4: Run tests to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_config_and_cli.py -v`
  Expected: PASS.

### Task 2 (M0.2): SQLAlchemy v2 Schema & Initial Alembic Migrations

**Files:**
- Modify: `backend/app/db/models.py`, `backend/app/db/session.py`, `backend/app/db/init_db.py`
- Create: `backend/alembic.ini`, `backend/alembic/env.py`, `backend/alembic/versions/0001_v2_schema.py`
- Test: `backend/tests/test_schema_migrations.py`

**Interfaces:**
- Consumes: `Settings` (`app.core.config`)
- Produces: SQLAlchemy 2.x models (`User`, `RefreshToken`, `TelemetryStore`, `Fleet`, `FleetAuditLog`, `Dataset`, `BackgroundJob`, `DatasetProcessingRun`, `SplitManifest`, `ModelVersion`, `TrainingRun`, `FleetDrive`, `ScoringRun`, `Prediction`, `Alert`, `MaintenanceRecommendation`, `SimulationRun`, `SimulationDailySummary`, `SystemSetting`) and Alembic `upgrade head` migration without raw `ALTER TABLE` hacks.

- [ ] **Step 1: Write failing tests for Alembic upgrade/downgrade and v2 model constraints**

```python
def test_alembic_upgrade_creates_all_v2_tables_without_smart_observations(tmp_path):
    db_url = f"sqlite:///{(tmp_path / 'alembic_test.db').as_posix()}"
    run_alembic_upgrade(db_url)
    insp = inspect(create_engine(db_url))
    tables = set(insp.get_table_names())
    assert {"telemetry_stores", "fleets", "fleet_drives", "background_jobs", "split_manifests", "simulation_runs"}.issubset(tables)
    assert "smart_observations" not in tables
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_schema_migrations.py -v`
  Expected: FAIL (`alembic.ini` / migration missing).

- [ ] **Step 3: Implement v2 SQLAlchemy models, Alembic config/migration, and clean `init_database`**
  - Define all 19 tables per Spec Section 3 in `backend/app/db/models.py` (with `BigInteger` for `capacity_bytes`, `token_version` on `User`, `TelemetryStore` immutability columns, `horizon_start_date`/`horizon_end_date` on `Prediction`, `workflow_status` + `drive_condition` on `Alert`).
  - Configure `backend/alembic.ini` and `backend/alembic/env.py` targeting `Base.metadata` and reading `Settings().DATABASE_URL`.
  - Generate `0001_v2_schema.py` and strip `_ensure_dataset_columns` from `backend/app/db/init_db.py`, retaining `DEFAULT_SETTINGS` seeding and stale-heartbeat recovery hooks.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_schema_migrations.py -v`
  Expected: PASS.

### Task 3 (M0.3): Resumable, Idempotent Non-Destructive v1->v2 Migration Script

**Files:**
- Create: `scripts/migrate_v1_to_v2.py`
- Test: `backend/tests/test_migration_v1_to_v2.py`

**Interfaces:**
- Consumes: Alembic migration API, `shutil.disk_usage`, `sqlite3`
- Produces: `run_migration(legacy_db_path: Path, legacy_uploads_dir: Path, target_root: Path, dry_run: bool = False, delete_legacy: bool = False) -> MigrationReport` writing `data/backups/migration_inventory.json`, `data/backups/migration_state.json`, and `data/sentryai.db`.

- [ ] **Step 1: Write failing tests covering disk preflight failure, wal_checkpoint, resumable checkpoints, and zero data deletion**

```python
def test_migration_checkpoints_wal_preserves_datasets_and_aborts_on_low_disk(tmp_path):
    legacy_db = _build_mock_v1_db(tmp_path / "backend" / "data" / "sentryai.db")
    report_fail = run_migration(legacy_db, tmp_path / "backend" / "data" / "uploads", tmp_path, min_free_bytes=10**15)
    assert report_fail.status == "blocked_insufficient_disk"
    assert legacy_db.exists()
    report_ok = run_migration(legacy_db, tmp_path / "backend" / "data" / "uploads", tmp_path, min_free_bytes=1024)
    assert report_ok.status == "completed"
    assert (tmp_path / "data" / "backups" / "migration_inventory.json").exists()
    # Re-running is idempotent
    report_rerun = run_migration(legacy_db, tmp_path / "backend" / "data" / "uploads", tmp_path, min_free_bytes=1024)
    assert report_rerun.status == "already_completed"
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_migration_v1_to_v2.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.migrate_v1_to_v2'`).

- [ ] **Step 3: Implement `scripts/migrate_v1_to_v2.py`**
  - Stage 1: Verify no active SQLite locks, execute `PRAGMA wal_checkpoint(TRUNCATE)` and `PRAGMA integrity_check`.
  - Stage 2: Inventory `users`, `datasets`, `system_settings`, `model_versions`, `smart_observations`, `predictions`, `alerts`, `maintenance_recommendations` and record explicit disposition (`migrated` vs `archived_read_only` vs `legacy_discard_candidate`) in `data/backups/migration_inventory.json`.
  - Stage 3: Check `shutil.disk_usage`; stop cleanly with exact required GB if unsafe; copy/backup SQLite (`sentryai_v1.db.bak`) only when headroom allows; move `uploads/` atomically on same filesystem (`shutil.move`) and verify sizes/SHA-256; initialize v2 DB with Alembic, import preserved users/settings/datasets, run `PRAGMA foreign_key_check`, and never delete legacy DB/Parquet automatically unless explicit `--confirm-prune-legacy` is passed after user verification.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_migration_v1_to_v2.py -v`
  Expected: PASS.

**Milestone M0 Gate:** Run `.venv\Scripts\python.exe -m pytest backend/tests/test_config_and_cli.py backend/tests/test_schema_migrations.py backend/tests/test_migration_v1_to_v2.py -v` and `ruff check backend/app scripts` -> ALL PASS.

---

## Milestone M1: Ingestion, Immutable Parquet TelemetryStores, Causal Features & Future Targets

### Task 4 (M1.1): Zip-Bomb Guarded Ingestion & Multi-File Schema Union

**Files:**
- Modify: `backend/app/ml/ingestion.py`
- Test: `backend/tests/test_ingestion_v2.py`

**Interfaces:**
- Produces: `extract_zip_safely(zip_path: Path, extract_dir: Path, max_entries: int = 2000, max_uncompressed_bytes: int = 20 * 1024**3) -> list[str]`, `inspect_dataset_files(...)`, `collect_schema_union(file_paths: list[str], selected_sheet: str | None = None) -> SchemaUnionResult`.

- [ ] **Step 1: Write failing tests for zip bomb limits, `is_relative_to` traversal, legacy `.xls` rejection, and union of differing CSV headers**

```python
def test_zip_bomb_entry_limit_and_multi_file_schema_union(tmp_path):
    # Zip with exceeding entry count fails
    bomb = _make_zip_with_n_entries(tmp_path / "bomb.zip", n=25)
    with pytest.raises(ValueError, match="entry limit"):
        extract_zip_safely(bomb, tmp_path / "out", max_entries=10)
    # File 1 missing smart_187_raw, File 2 includes it -> union keeps both
    union = collect_schema_union([str(f1), str(f2)])
    assert "smart_187_raw" in union.all_columns
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_ingestion_v2.py -v`
  Expected: FAIL (`collect_schema_union` undefined; `extract_zip_safely` lacks limits).

- [ ] **Step 3: Refactor `backend/app/ml/ingestion.py`**
  - Replace `startswith` Zip-Slip check with `target_path.is_relative_to(extract_root)`.
  - Enforce cumulative extracted byte counter + entry count cap inside `zf.open` streaming loop.
  - Drop dead `load_dataset_dataframe`, duplicate `if lower == "date":`, and `.xls` (`xlrd`) branch.
  - Implement `collect_schema_union` reading headers across all files (and `openpyxl` sheets) so Pass 1/2 never drops columns missing from `file_paths[0]`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_ingestion_v2.py -v`
  Expected: PASS.

### Task 5 (M1.2): Deterministic CRC32 32-Bucket Partitioner, Precision Guard & Immutable Store Compaction

**Files:**
- Create: `backend/app/ml/partitioning.py`
- Test: `backend/tests/test_partitioning_and_precision.py`

**Interfaces:**
- Consumes: `collect_schema_union` (`app.ml.ingestion`)
- Produces: `stable_bucket_id(serial: str, bucket_count: int = 32) -> int`, `resolve_column_arrow_type(col: str, max_abs_val: float | None, is_integer_like: bool) -> pa.DataType`, `shard_files_to_staging_buckets(...)`, `compact_store_version(base_store_dir: Path, delta_dirs: list[Path], out_store_dir: Path, bucket_count: int = 32) -> StoreBuildStats`, `query_drive_history(store_dir: Path, delta_dirs: list[Path], serial: str, bucket_count: int = 32, columns: list[str] | None = None) -> pd.DataFrame`.

- [ ] **Step 1: Write failing tests for deterministic CRC32 bucketing, `int64` precision preservation on `capacity_bytes`/`smart_241_raw`, and immutable compaction**

```python
def test_precision_preserved_for_large_counters_and_immutable_compaction(tmp_path):
    assert stable_bucket_id("ZCH001", 32) == zlib.crc32(b"ZCH001") % 32
    large_val = 12_000_138_625_024  # loses precision in float32
    dt = resolve_column_arrow_type("capacity_bytes", max_abs_val=float(large_val), is_integer_like=True)
    assert dt == pa.int64()
    dt_lba = resolve_column_arrow_type("smart_241_raw", max_abs_val=2.5e11, is_integer_like=True)
    assert dt_lba == pa.int64()
    # Compaction writes to new out_store_dir without touching base_store_dir mtimes/bytes
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_partitioning_and_precision.py -v`
  Expected: FAIL (`ModuleNotFoundError: No module named 'app.ml.partitioning'`).

- [ ] **Step 3: Implement `backend/app/ml/partitioning.py`**
  - Use `zlib.crc32(serial.strip().encode("utf-8")) % bucket_count`.
  - Keep `capacity_bytes` as `pa.int64()`, and any raw counter with `max_abs > 16_777_216` as `pa.int64()` (if integer-like) or `pa.float64()` (never truncating precision in `float32`); bounded counters use `pa.float32()`.
  - Support streaming Pass 1 sharding into 32 staging buckets and `compact_store_version` creating a **new** immutable version directory while checking disk headroom first.
  - Implement `query_drive_history` projecting requested columns from the single `bucket_{bid:02d}.parquet` (+ uncompacted deltas) using `filters=[("serial_number", "=", serial)]`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_partitioning_and_precision.py -v`
  Expected: PASS.

### Task 6 (M1.3): Per-Attribute Gap-Bounded Causal Features, Raw Missingness Flags & Late-Arrival Recomputation

**Files:**
- Create: `backend/app/ml/features.py`
- Modify: `backend/app/ml/preprocessing.py` (delegate to `ingestion`, `partitioning`, `features`, and retire legacy single-file parquet writer)
- Test: `backend/tests/test_causal_features_and_parity.py`

**Interfaces:**
- Consumes: `partitioning` (`app.ml.partitioning`)
- Produces: `FEATURE_ENG_VERSION = "v2"`, `deduplicate_bucket_df(df: pd.DataFrame) -> tuple[pd.DataFrame, DedupStats]`, `compute_causal_features_for_bucket(df: pd.DataFrame, max_ffill_gap_days: int = 3, missing_strategy: str = "causal_ffill") -> pd.DataFrame`, `preprocess_to_telemetry_store(...) -> StoreBuildResult`, `apply_incremental_snapshot_to_buckets(...)`.

- [ ] **Step 1: Write failing tests for per-attribute elapsed `ffill`, raw missingness preservation, late arrivals, no future leakage, and in-memory parity across chunk sizes**

```python
def test_per_attribute_gap_bounded_ffill_late_arrival_and_reference_parity(tmp_path):
    # Drive has valid smart_5_raw=10 on Jan 1, observed rows Jan 2-4 with smart_5_raw=NaN, row on Jan 5 with NaN
    # Gap from Jan 1 is 4 days > max_ffill_gap_days=3 -> Jan 5 MUST stay NaN and smart_5_raw_raw_missing == 1!
    out = compute_causal_features_for_bucket(df_gap, max_ffill_gap_days=3)
    assert pd.isna(out.loc[out["date"] == "2024-01-05", "smart_5_raw"].iloc[0])
    assert out.loc[out["date"] == "2024-01-05", "smart_5_raw_raw_missing"].iloc[0] == 1
    assert "drive_observed_days" not in out.columns
    # Perturbing row t+1 does not change features at t; chunk_size 10 vs 500 produces identical output (atol=1e-5)
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_causal_features_and_parity.py -v`
  Expected: FAIL (`features.py` missing).

- [ ] **Step 3: Implement `backend/app/ml/features.py` and refactor `preprocessing.py`**
  - Deterministic duplicate ranking: `(failure == 1)` > higher non-null SMART count > latest ingestion order.
  - Truncate strictly post-failure rows (`date > first_failure_date`).
  - Record `*_raw_missing` (`int8`) *before* imputation.
  - Per-column elapsed-day `ffill`: compute `last_valid_date[col]` vectorized via `where(col.notna(), date).groupby(serial).ffill()`; fill value only where `(date - last_valid_date[col]).dt.days <= max_ffill_gap_days`.
  - Compute strictly causal `*_delta_1d`, `*_delta_7d` (`[t-10d, t-5d]`), `*_roll7_mean`, `*_roll7_max` (`[t-6d, t]`, `min_periods=2`), plus metadata `history_obs_count`, `days_since_prev_obs`, `is_cold_start`.
  - Support `apply_incremental_snapshot_to_buckets`: when late observations arrive at `t_min`, pull `[t_min - 14d, max_existing]` for affected drives, merge/dedup, and recompute causal features for all `date >= t_min`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_causal_features_and_parity.py -v`
  Expected: PASS.

### Task 7 (M1.4): Strictly Future `(t, t+H]` Target Builder & Right-Censoring Exclusion

**Files:**
- Create: `backend/app/ml/targets.py`
- Test: `backend/tests/test_targets_censoring.py`

**Interfaces:**
- Produces: `attach_future_failure_targets(df: pd.DataFrame, horizon_days: int = 14) -> pd.DataFrame` adding `is_eligible` (`bool`), `outcome_status` (`"confirmed_positive" | "confirmed_negative" | "right_censored" | "ineligible_failure_day"`), and `target_will_fail` (`Int8` nullable: `1`, `0`, `pd.NA`).

- [ ] **Step 1: Write failing tests for `(t, t+H]` interval, `failure==1` exclusion, and right-censoring boundaries**

```python
def test_strict_future_interval_and_censoring_boundaries():
    # Drive A fails on Jan 15 (horizon=14):
    # - Jan 1 (14 days before) -> eligible=True, outcome='confirmed_positive', target=1
    # - Jan 15 (failure==1 day) -> eligible=False, outcome='ineligible_failure_day', target=NA
    # Drive B healthy, last observed Jan 20:
    # - Jan 6 (20 - 6 = 14 >= H) -> eligible=True, outcome='confirmed_negative', target=0
    # - Jan 7 (20 - 7 = 13 < H)  -> eligible=True, outcome='right_censored', target=NA
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_targets_censoring.py -v`
  Expected: FAIL (`targets.py` missing).

- [ ] **Step 3: Implement `backend/app/ml/targets.py`**
  - Vectorize `drive_last_date = df.groupby("serial_number")["date"].transform("max")` and `drive_fail_date = df[df["failure"] == 1].groupby("serial_number")["date"].min()`.
  - Mark `is_eligible = (df["failure"] == 0) & (fail_date.isna() | (df["date"] < fail_date))`.
  - Compute `days_to_fail = (fail_date - df["date"]).dt.days` and `days_observed_after = (drive_last_date - df["date"]).dt.days`.
  - Apply exact `(t, t + H]` rules: `1 <= days_to_fail <= H` -> `1` (`confirmed_positive`), else `days_observed_after >= H` -> `0` (`confirmed_negative`), else `pd.NA` (`right_censored`).

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_targets_censoring.py -v`
  Expected: PASS.

**Milestone M1 Gate:** Run `.venv\Scripts\python.exe -m pytest backend/tests/test_ingestion_v2.py backend/tests/test_partitioning_and_precision.py backend/tests/test_causal_features_and_parity.py backend/tests/test_targets_censoring.py -v` -> ALL PASS.

---

## Milestone M2: Training, Calibration, Evaluation & Zero-Pickle v2 Artifacts

### Task 8 (M2.1): Dual-Mode Splitting (`60/10/10/20` Drive-Disjoint & Multi-Boundary OOT Purging)

**Files:**
- Modify: `backend/app/ml/splitting.py`
- Test: `backend/tests/test_splitting_v2.py`

**Interfaces:**
- Produces: `SplitConfig`, `SplitManifestResult`, `build_drive_disjoint_split(store_dir: Path, bucket_count: int, horizon_days: int, ratios=(0.6, 0.1, 0.1, 0.2), seed: int = 42, out_manifest_path: Path = ...) -> SplitManifestResult`, `build_out_of_time_split(...) -> SplitManifestResult`.

- [ ] **Step 1: Write failing tests for 4-cohort drive-disjoint stratification, sparse strata collapse warning, and multi-boundary H-day OOT purging**

```python
def test_drive_disjoint_4way_and_multi_boundary_oot_purge(tmp_path):
    # Drive-disjoint: 0 overlapping serials across train, val_cal, val_select, test; rare model strata emit warning
    # OOT: cutoffs T1, T2, T3 with purge=14 days -> zero rows inside (T1, T1+14], (T2, T2+14], (T3, T3+14]
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_splitting_v2.py -v`
  Expected: FAIL (`build_drive_disjoint_split` / 4-way split missing).

- [ ] **Step 3: Implement `backend/app/ml/splitting.py`**
  - Stream bucket summaries `(serial_number, model, min_date, max_date, failure_date, confirmed_pos_count, confirmed_neg_count, censored_count)`.
  - Stratify drives across `(observed_failure, model, event_period_quartile)` collapsing strata `< 5` drives cleanly with structured warnings.
  - Persist `(serial_number, cohort)` to Parquet `manifest_parquet_path` plus complete `split_stats_json` (warning if positives `< 10` drives or `< 30` rows).
  - For OOT mode, enforce `purge_days >= horizon_days` across every consecutive cutoff boundary (`Train -> Val-Cal -> Val-Select -> Test`) and distinguish *previously observed surviving drives* vs. *entirely unseen drives*.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_splitting_v2.py -v`
  Expected: PASS.

### Task 9 (M2.2): `Val-Cal` Calibration & `Val-Select` Non-Trivial F2/Alert-Budget Threshold Optimization

**Files:**
- Create: `backend/app/ml/calibration.py`
- Test: `backend/tests/test_calibration_thresholds.py`

**Interfaces:**
- Produces: `CalibratorArtifact`, `ThresholdSelectionResult`, `fit_and_select_calibrator(raw_probs_cal: np.ndarray, y_cal: np.ndarray, raw_probs_sel: np.ndarray, y_sel: np.ndarray) -> tuple[CalibratorArtifact, dict]`, `apply_calibrator(cal: CalibratorArtifact, probs: np.ndarray) -> np.ndarray`, `select_operational_thresholds(dates_sel: np.ndarray, cal_probs_sel: np.ndarray, y_sel: np.ndarray, alert_budget_per_10k: float = 50.0) -> ThresholdSelectionResult`.

- [ ] **Step 1: Write failing tests for ECE/Brier improvement, `0`-eligible-day handling, unsatisfiable budget rejection, and trivial zero-alert rejection**

```python
def test_threshold_selection_rejects_trivial_zero_alerts_and_handles_empty_days():
    # Budget so strict (0.0 per 10k) that no threshold flags any drive -> constraints_unsatisfied, NEVER t=1.0!
    res = select_operational_thresholds(dates, probs, y, alert_budget_per_10k=0.0)
    assert res.status == "constraints_unsatisfied"
    # Valid budget -> t_high > t_medium, flagged_rate <= budget, handles days with 0 drives
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_calibration_thresholds.py -v`
  Expected: FAIL (`calibration.py` missing).

- [ ] **Step 3: Implement `backend/app/ml/calibration.py`**
  - Implement JSON-serializable Platt (`LogisticRegression` on clipped `logit(p)`) and Isotonic (`IsotonicRegression(out_of_bounds="clip")` storing finite monotonic `x_thresholds`, `y_thresholds`) calibrators, plus 10-bin ECE and Brier calculation.
  - Implement threshold search over candidate quantiles/values on `Val-Select`: compute per-day flagged rate across days with `eligible > 0`, maximize observation $F_2$-score subject to `mean_daily_flagged_per_10k <= alert_budget_per_10k` and `flagged > 0` and `recall > 0` (when `y_sel.sum() > 0`). Pick `t_high > t_medium` maximizing $F_1$ with non-zero alerts. Return `"constraints_unsatisfied"` cleanly if no candidate passes.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_calibration_thresholds.py -v`
  Expected: PASS.

### Task 10 (M2.3): LightGBM + Logistic/SGD Baseline + Prevalence Baseline Training & Event/Lead-Time Evaluation

**Files:**
- Modify: `backend/app/ml/training.py`, `backend/app/ml/explainability.py`
- Test: `backend/tests/test_training_eval_v2.py`

**Interfaces:**
- Consumes: `splitting`, `targets`, `calibration`
- Produces: `train_all_models_from_store(...) -> TrainingOutcome` evaluating LightGBM, Logistic/SGD Baseline (with Train-only `SimpleImputer` + `StandardScaler` + `OneHotEncoder`), and Prevalence Baseline on identical splits, reporting observation-level AND deduplicated unique-drive event recall, alert burden, lead-time IQR/median/p90, and reduced-schema masked validation checks.

- [ ] **Step 1: Write failing tests verifying Train-only imputation/resampling, no double-counting of drive failures, lead-time calculation, and baseline comparison**

```python
def test_training_keeps_val_test_untouched_and_computes_unique_drive_event_metrics(tmp_path):
    outcome = train_all_models_from_store(...)
    assert outcome.prevalence_baseline["roc_auc"] == 0.5
    assert outcome.test_metrics["lightgbm"]["unique_failed_drives"] == expected_test_failed_drives
    assert outcome.test_metrics["lightgbm"]["caught_failed_drives"] <= expected_test_failed_drives  # no double count!
    assert "drive_observed_days" not in outcome.lgbm_bundle.selected_features
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_training_eval_v2.py -v`
  Expected: FAIL (`train_all_models_from_store` undefined).

- [ ] **Step 3: Refactor `backend/app/ml/training.py` and `explainability.py`**
  - Stream `Train` / `Val-Cal` / `Val-Select` / `Test` directly from the 32 Parquet buckets using `SplitManifest`. Resample healthy negatives **inside `Train` only** when `len(Train) > max_training_rows`.
  - Remove Random Forest completely.
  - Fit `SGDClassifier(loss="log_loss")` (with Train-only fitted medians, `StandardScaler`, `OneHotEncoder`, and `*_raw_missing` indicators) and `LGBMClassifier` (preserving native `NaN` + explicit `model` category ID map).
  - Run `fit_and_select_calibrator` (`Val-Cal`), `select_operational_thresholds` (`Val-Select`), and single-pass `Test` evaluation including observation-level metrics, unique-drive event deduplication, detection lead times, and Wilson CI / low-positive uncertainty warnings.
  - Also run masked reduced-schema validation on `Val-Select` (dropping optional SMART/lag features) to populate `reduced_schema_validation_json`.
  - Update `explainability.py`: `TreeExplainer` for LightGBM Booster (`model_str`) + exact standardized log-odds `w_i * z_i` attribution helper for linear model.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_training_eval_v2.py -v`
  Expected: PASS.

### Task 11 (M2.4): Zero-Pickle `sentryai_artifact_v2` Format, Isolated Subprocess Verifier & Cross-Schema Inference Gate

**Files:**
- Create: `backend/app/ml/artifacts.py`, `backend/app/ml/verify_artifact.py`
- Modify: `backend/app/ml/predictor.py`
- Test: `backend/tests/test_artifacts_and_compatibility.py`

**Interfaces:**
- Produces: `export_artifact_v2(...) -> Path`, `verify_artifact_subprocess(zip_or_dir: Path, timeout_sec: int = 30) -> ArtifactVerificationResult`, `check_schema_compatibility(manifest: ArtifactManifestV2, columns: list[str], col_units: dict) -> CompatibilityReport`, `score_dataframe_with_artifact(...) -> list[DrivePredictionOutput]`.

- [ ] **Step 1: Write failing tests for RFC-8259 JSON (`NaN` rejection), checksum tamper rejection, isolated subprocess timeout/smoke test, required vs optional missing features, and `UNSCORABLE` drives**

```python
def test_artifact_v2_rejects_nan_json_tamper_and_missing_required_features(tmp_path):
    zip_path = export_artifact_v2(lgbm_bundle, tmp_path / "model.zip")
    res = verify_artifact_subprocess(zip_path)
    assert res.technical_verified is True
    # Tamper manifest with bare NaN literal -> fails strict JSON parse
    bad_zip = _inject_nan_in_manifest(zip_path, tmp_path / "bad.zip")
    with pytest.raises(ValueError, match="strict JSON"):
        verify_artifact_subprocess(bad_zip)
    # Missing required feature -> marked UNSCORABLE, never fabricated prob
    preds = score_dataframe_with_artifact(zip_path, df_missing_smart_5)
    assert preds[0].scoring_status == "unscorable_missing_required"
    assert preds[0].calibrated_probability is None
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_artifacts_and_compatibility.py -v`
  Expected: FAIL (`artifacts.py` / `verify_artifact.py` missing).

- [ ] **Step 3: Implement `artifacts.py`, `verify_artifact.py`, and refactor `predictor.py`**
  - Export `manifest.json`, `preprocessor.json`, `calibrator.json`, and `model.txt` / `linear_model.json` using `json.dumps(..., allow_nan=False)`. Generate 3 smoke vectors (`normal`, `missing_nan_cold_start`, `extreme_counters`).
  - `verify_artifact.py`: standalone CLI entrypoint invoked via `subprocess.run(..., timeout=30)` validating archive size (`<= 50 MB`), expanded size (`<= 100 MB`), entry count (`<= 20`), Zip-Slip/symlinks, strict RFC-8259 JSON (`parse_constant` rejecting `NaN`/`Infinity`), finite numeric checks, SHA-256 digests, LightGBM tree/node limits (`max_trees <= 5000`), and smoke-vector numerical reproduction (`atol=1e-4`).
  - `predictor.py`: enforce `feature_eng_version`, `prediction_horizon_days`, `required: true` features, `>= 80%` overlap, per-drive missing ratio (`<= 70%`), and mark non-conforming drives `UNSCORABLE`. Never call `joblib.load` or `pickle`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_artifacts_and_compatibility.py -v`
  Expected: PASS.

**Milestone M2 Gate:** Run `.venv\Scripts\python.exe -m pytest backend/tests/test_splitting_v2.py backend/tests/test_calibration_thresholds.py backend/tests/test_training_eval_v2.py backend/tests/test_artifacts_and_compatibility.py -v` and confirm `Select-String -Pattern "joblib|pickle" backend/app scripts` returns 0 matches -> PASS.

---

## Milestone M3: Isolated Worker, Hardened Auth, Fleet Scoring & Decoupled Triage

### Task 12 (M3.1): Atomic-Claim Subprocess Worker (`app/worker.py`) with Heartbeats & Cross-Platform Cancellation

**Files:**
- Create: `backend/app/worker.py`, `backend/app/services/job_service.py`
- Test: `backend/tests/test_worker_jobs.py`

**Interfaces:**
- Produces: `enqueue_job(db: Session, job_type: str, target_type: str, target_id: int, lock_key: str, payload: dict, user_id: int | None) -> BackgroundJob`, `claim_job_atomically(db: Session, job_id: int, worker_id: str) -> BackgroundJob | None`, `reconcile_stale_jobs_on_startup(db: Session, stale_seconds: int = 60)`, `request_job_cancellation(db: Session, job_id: int)`.

- [ ] **Step 1: Write failing tests for atomic claiming, duplicate `lock_key` rejection, queued job preservation on restart, stale heartbeat recovery, and cancellation cleanup**

```python
def test_atomic_claim_lock_conflict_and_restart_preserves_queued_jobs(db_session, tmp_path):
    j1 = enqueue_job(db_session, "preprocess", "dataset", 1, "preprocess:ds:1", {}, 1)
    with pytest.raises(DuplicateJobError):
        enqueue_job(db_session, "preprocess", "dataset", 1, "preprocess:ds:1", {}, 1)
    # Queued job survives startup reconciliation; stale-heartbeat running job fails cleanly
    reconcile_stale_jobs_on_startup(db_session, stale_seconds=60)
    db_session.refresh(j1)
    assert j1.status == "queued"
    assert claim_job_atomically(db_session, j1.id, "worker-a") is not None
    assert claim_job_atomically(db_session, j1.id, "worker-b") is None
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_worker_jobs.py -v`
  Expected: FAIL (`worker.py` / `job_service.py` missing).

- [ ] **Step 3: Implement `backend/app/services/job_service.py` and `backend/app/worker.py`**
  - Atomic claim via SQLAlchemy `UPDATE ... WHERE id=:id AND status='queued'` returning `rowcount == 1`.
  - Enforce `MAX_CONCURRENT_JOBS` check before spawning subprocess; queue excess jobs cleanly so a finishing worker dispatches the next queued job.
  - Periodic `heartbeat_at` + `psutil` RSS updates; cooperative `cancel_requested` check removes `.tmp` staging files and terminates safely cross-platform (`SIGTERM` / Windows `TerminateProcess` fallback after timeout).

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_worker_jobs.py -v`
  Expected: PASS.

### Task 13 (M3.2): Hardened Auth, RBAC (`require_admin`), Token Versioning & Rate Limiting

**Files:**
- Modify: `backend/app/core/security.py`, `backend/app/api/deps.py`, `backend/app/api/v1/auth.py`, `backend/app/schemas/auth.py`
- Create: `backend/app/core/rate_limit.py`, `backend/app/api/v1/admin.py`
- Test: `backend/tests/test_auth_rbac.py`

**Interfaces:**
- Produces: `SlidingWindowLimiter`, updated `get_current_user` checking `user.token_version == payload["tv"]`, `require_admin`, `POST /api/v1/auth/refresh`, `POST /api/v1/auth/logout`, `POST /api/v1/admin/users/{id}/reset-password`, `PATCH /api/v1/admin/users/{id}/role`.

- [ ] **Step 1: Write failing tests verifying public `/register` never assigns `admin`, `token_version` invalidates access/refresh tokens on reset, and `engineer` gets `403` on admin routes**

```python
async def test_public_register_always_engineer_and_password_reset_revokes_tokens(client, admin_headers):
    reg = await client.post("/api/v1/auth/register", json={"full_name": "First", "email": "first@ex.com", "password": "Password123!"})
    assert reg.status_code == 201
    assert reg.json()["user"]["role"] == "engineer"
    # Admin resets password -> previous access & refresh tokens immediately rejected (401)
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_auth_rbac.py -v`
  Expected: FAIL (`reg` currently gives `admin` when user count == 0; `admin.py` missing).

- [ ] **Step 3: Implement auth hardening, `rate_limit.py`, and `admin.py`**
  - Hardcode `role="engineer"` in `POST /auth/register`.
  - Remove `/auth/forgot-password` and `/auth/reset-password` HTTP endpoints completely.
  - Embed `tv: user.token_version` in access tokens; verify in `get_current_user`.
  - Persist hashed refresh tokens in `refresh_tokens`; rotate on `/auth/refresh`; revoke all on `/auth/logout`, `change-password`, and `POST /admin/users/{id}/reset-password`.
  - Add `SlidingWindowLimiter` dependency to `/auth/login` and `/auth/register`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_auth_rbac.py -v`
  Expected: PASS.

### Task 14 (M3.3): Datasets, Splits, Immutable TelemetryStore References & Models APIs

**Files:**
- Modify: `backend/app/schemas/dataset.py`, `backend/app/schemas/ml.py`, `backend/app/services/dataset_service.py`, `backend/app/services/training_service.py`, `backend/app/api/v1/datasets.py`, `backend/app/api/v1/models.py`
- Create: `backend/app/api/v1/splits.py`, `backend/app/api/v1/system.py`
- Test: `backend/tests/test_datasets_models_api.py`

**Interfaces:**
- Produces: Pydantic schemas & REST routes for `/datasets*` (`409` delete protection when `TelemetryStore` is referenced), `/datasets/{id}/splits`, `/models/train` (never auto-activates or scores after training!), `/models/import` (runs `verify_artifact_subprocess`), `/models/versions/{id}/evaluate`, `/system/health`, `/system/resources`, `/jobs*`.

- [ ] **Step 1: Write failing tests for `409` delete protection on referenced TelemetryStore, split creation, no auto-activation after training, and Colab import subprocess gate**

```python
async def test_delete_referenced_dataset_returns_409_and_training_does_not_auto_activate(client, admin_headers):
    # Create dataset -> preprocess -> create fleet linked to store -> DELETE dataset must return 409
    # Run training -> active fleet model remains unchanged (None)
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_datasets_models_api.py -v`
  Expected: FAIL (`409` protection / `/splits` / `/system/resources` missing).

- [ ] **Step 3: Implement datasets, splits, models, and system APIs + worker handlers**
  - Enforce `require_admin` on all mutating dataset, split, model, and job-cancel endpoints.
  - Wire `dataset_service` & `training_service` to enqueue jobs via `job_service` rather than spawning `threading.Thread`.
  - Delete unreferenced disk uploads/stores cleanly on `DELETE /datasets/{id}`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_datasets_models_api.py -v`
  Expected: PASS.

### Task 15 (M3.4): Fleet Longitudinal Snapshots, Stale-Aware Scoring, Audit Rollback & Decoupled Triage

**Files:**
- Create: `backend/app/schemas/fleet.py`, `backend/app/services/fleet_service.py`, `backend/app/api/v1/fleets.py`
- Modify: `backend/app/schemas/alert.py`, `backend/app/schemas/settings.py`, `backend/app/services/prediction_service.py`, `backend/app/services/alert_service.py`, `backend/app/services/recommendation_service.py`, `backend/app/api/v1/settings.py`, `backend/app/api/v1/router.py`, `backend/app/main.py`
- Remove: legacy `backend/app/api/v1/drives.py`, `predictions.py`, `alerts.py`, `recommendations.py`, `dashboard.py` (consolidated cleanly under `/fleets/{id}/*`)
- Test: `backend/tests/test_fleet_scoring_and_triage.py`

**Interfaces:**
- Produces: Fleet REST APIs (`/fleets`, `/fleets/{id}/snapshots`, `/compact`, `/activate-model/{model_id}`, `/rollback-model`, `/thresholds`, `/score`, `/overview`, `/drives`, `/drives/{serial}`, `/alerts`, `/recommendations`), `horizon_start_date`/`horizon_end_date` persistence, decoupled `workflow_status`/`drive_condition`, alert reopen on escalation, and `MEDIUM`/`HIGH` deduplicated recommendations.

- [ ] **Step 1: Write failing tests for 7-day recency window, partial snapshots, horizon date semantics, alert condition transitions/reopen, `MEDIUM`/`HIGH`-only recommendations, and external-metrics acknowledgement**

```python
async def test_fleet_scoring_eligibility_stale_horizon_and_alert_reopen(client, admin_headers, engineer_headers):
    # Partial snapshot upload preserves recent active drives without marking absent drives failed
    # Stale drive (>7d) excluded from scoring; active alert condition updates to 'stale_telemetry'
    # Colab model activation fails without acknowledge_external_metrics=True, succeeds with audit log
    # Resolved alert reopens (escalation_count == 2) when newer observation escalates to HIGH
    # LOW-risk drives create 0 MaintenanceRecommendation rows
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_fleet_scoring_and_triage.py -v`
  Expected: FAIL (`fleets.py` / `fleet_service.py` missing).

- [ ] **Step 3: Implement `fleet_service.py`, `prediction_service.py`, `alert_service.py`, `recommendation_service.py`, `fleets.py`, and update `router.py`/`main.py`**
  - Implement zero-copy fleet creation (`base_telemetry_store_id`), incremental delta ingestion (with late-arrival feature recomputation), immutable compaction creating `vN+1` `TelemetryStore`, and per-fleet activation/rollback + audit log.
  - Score surviving drives using `(t, t + H]` horizon fields (`horizon_start_date=t`, `horizon_end_date=t+H`, `telemetry_age_days=scored_as_of_date - t`).
  - Implement single-drive Parquet history retrieval in `GET /fleets/{id}/drives/{serial}` and `Alert` / `MaintenanceRecommendation` deduplication + lifecycle transitions.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_fleet_scoring_and_triage.py -v`
  Expected: PASS.

**Milestone M3 Gate:** Run `.venv\Scripts\python.exe -m pytest backend/tests/test_worker_jobs.py backend/tests/test_auth_rbac.py backend/tests/test_datasets_models_api.py backend/tests/test_fleet_scoring_and_triage.py -v` -> ALL PASS.

---

## Milestone M4: First-Class Historical Simulation

### Task 16 (M4.1): As-Of Cohort Replay Engine, 100%-Cohort Metrics & Simulation Isolation

**Files:**
- Create: `backend/app/ml/simulation.py`, `backend/app/services/simulation_service.py`, `backend/app/schemas/simulation.py`, `backend/app/api/v1/simulations.py`
- Modify: `backend/app/worker.py`, `backend/app/api/v1/router.py`
- Test: `backend/tests/test_historical_simulation.py`

**Interfaces:**
- Consumes: `artifacts`, `predictor`, `targets`, `splitting`, `partitioning`
- Produces: `run_historical_simulation(...) -> SimulationOutcome`, API routes `GET/POST /simulations`, `GET /simulations/{id}`, `GET /simulations/{id}/days/{sim_date}`, `DELETE /simulations/{id}`.

- [ ] **Step 1: Write failing tests for as-of eligibility (no future failure peeking), 100% cohort metrics vs `top_k_per_day`, `0`-eligible-day safety, simulation-operational parity, and operational alert isolation**

```python
def test_simulation_as_of_eligibility_metrics_over_full_cohort_and_alert_isolation(db_session, tmp_path):
    # Drive fails on Day 12: active/eligible on Day 1..11, excluded starting Day 12
    # top_k_per_day=2 while 5 drives are HIGH -> daily high_risk_count == 5 (NOT 2!), top_flagged_json len == 2
    # Operational alerts table count stays 0 after simulation
    # Day 10 simulated probability == standalone operational predictor probability for same drive/date
```

- [ ] **Step 2: Run test to verify it fails**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_historical_simulation.py -v`
  Expected: FAIL (`simulation.py` missing).

- [ ] **Step 3: Implement `backend/app/ml/simulation.py`, `simulation_service.py`, `simulations.py`, and wire `worker.py`**
  - Single-pass bucket scoring across simulation drives within `[start_date, end_date]` using strictly causal features `<= t`.
  - Compute exact cohort-wide observation & unique-drive event metrics, daily alert burden, first-alert lead times, and censored counts (`outcome_status == "right_censored"`).
  - Persist `SimulationRun`, `SimulationDailySummary` (`top_k_per_day` display list only), and optional deletable `detail_parquet_path` (checked via disk preflight). Enforce `DELETE /simulations/{id}` cleanup without modifying `TelemetryStore` or `ModelVersion`.

- [ ] **Step 4: Run test to verify pass**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests/test_historical_simulation.py -v`
  Expected: PASS.

**Milestone M4 Gate:** Run `.venv\Scripts\python.exe -m pytest backend/tests/test_historical_simulation.py -v` -> PASS.

---

## Milestone M5: Cohesive 7-Page Frontend Redesign & Integration

### Task 17 (M5.1): Design Tokens, Strict Types, Single-Flight `401` Refresh Client, ErrorBoundary & Vitest Setup

**Files:**
- Modify: `frontend/package.json`, `frontend/tailwind.config.js`, `frontend/src/index.css`, `frontend/src/types/index.ts`, `frontend/src/api/client.ts`, `frontend/src/context/AuthContext.tsx`, `frontend/src/components/Layout.tsx`, `frontend/src/App.tsx`
- Create: `frontend/vitest.config.ts`, `frontend/src/context/WorkspaceContext.tsx`, `frontend/src/components/ErrorBoundary.tsx`, `frontend/src/components/JobDrawer.tsx`, `frontend/src/__tests__/authAndNav.test.tsx`

**Interfaces:**
- Produces: Semantic Tailwind tokens (`surface-*`, `border-subtle`, `accent-*`), strict TypeScript interfaces (`Fleet`, `TelemetryStore`, `DrivePrediction`, `AlertItem`, `RecommendationItem`, `ModelVersion`, `SimulationRun`, `BackgroundJob`), single-flight `apiRequest` auto-refresh on `401`, `WorkspaceContext` (`activeFleet`, `fleets`, `healthStatus`, `jobs`), and 3-group / 7-page `React.lazy` router.

- [ ] **Step 1: Write failing Vitest test for single-flight `401` token refresh, real `/system/health` polling, and RBAC nav visibility**

```tsx
it('refreshes access token once across concurrent 401 responses and hides admin nav for engineers', async () => {
  localStorage.setItem('sentryai_access_token', 'expired');
  localStorage.setItem('sentryai_refresh_token', 'valid-refresh');
  await Promise.all([apiRequest('/fleets'), apiRequest('/system/health')]);
  expect(refreshCalls).toBe(1);
  renderAppWithRole('engineer');
  expect(screen.queryByText('Models & Settings')).not.toBeInTheDocument();
  expect(screen.getByText('API Healthy')).toBeInTheDocument();
});
```

- [ ] **Step 2: Run Vitest to verify it fails**
  Run: `cd frontend; npx vitest run src/__tests__/authAndNav.test.tsx`
  Expected: FAIL (`vitest` / `WorkspaceContext` not configured).

- [ ] **Step 3: Implement frontend foundation, tokens, single-flight refresh, `JobDrawer`, `ErrorBoundary`, and `Layout`**
  - Add `vitest`, `@testing-library/react`, `@testing-library/jest-dom`, `jsdom` devDependencies in `frontend/package.json`.
  - Replace hardcoded hexes with semantic Tailwind theme tokens; implement `Layout` with Fleet Selector, live `/system/health` badge, `JobDrawer` trigger, and 3 grouped nav sections (`Operations`, `Evaluation & Simulation`, `Data & Admin Lab`).

- [ ] **Step 4: Run Vitest to verify pass**
  Run: `cd frontend; npx vitest run src/__tests__/authAndNav.test.tsx`
  Expected: PASS.

### Task 18 (M5.2): Operations Pages (`OverviewPage`, `DriveExplorerPage`, `DriveDetailPage`, `TriageQueuePage`)

**Files:**
- Modify: `frontend/src/pages/OverviewPage.tsx`, `frontend/src/pages/DriveDetailPage.tsx`
- Create: `frontend/src/pages/DriveExplorerPage.tsx`, `frontend/src/pages/TriageQueuePage.tsx`
- Test: `frontend/src/__tests__/operationsPages.test.tsx`

**Interfaces:**
- Consumes: `/fleets/{id}/*` endpoints and `WorkspaceContext`
- Produces: Fleet-scoped Overview (with external-metrics persistent banner when unverified), debounced `DriveExplorerPage` (Surviving vs. Historical Failed tabs, `UNSCORABLE`/cold-start badges), `DriveDetailPage` (Parquet multi-day chart, `horizon_start_date -> horizon_end_date`, `telemetry_age_days`, SHAP/linear sensitivity disclaimer), and `TriageQueuePage` (Alerts `workflow_status` + `drive_condition` & `MEDIUM`/`HIGH` Recommendations with resolution note modal).

- [ ] **Step 1: Write failing Vitest tests for external-metrics warning banner, debounced search, `horizon_start_date -> horizon_end_date` rendering, and triage resolution note modal**

```tsx
it('displays external-metrics warning, horizon dates, and requires custom resolution note', async () => {
  renderOverviewWithActiveModel({ scientific_status: 'externally_reported_unverified' });
  expect(screen.getByText(/Externally Supplied Metrics/i)).toBeInTheDocument();
  renderDriveDetail({ horizon_start_date: '2024-03-10', horizon_end_date: '2024-03-24', telemetry_age_days: 3 });
  expect(screen.getByText(/2024-03-10.*2024-03-24/)).toBeInTheDocument();
  expect(screen.getByText(/3d old/i)).toBeInTheDocument();
});
```

- [ ] **Step 2: Run Vitest to verify fail** -> `cd frontend; npx vitest run src/__tests__/operationsPages.test.tsx`
- [ ] **Step 3: Implement `OverviewPage`, `DriveExplorerPage`, `DriveDetailPage`, and `TriageQueuePage`**
- [ ] **Step 4: Run Vitest to verify pass** -> `cd frontend; npx vitest run src/__tests__/operationsPages.test.tsx`

### Task 19 (M5.3): Evaluation & Simulation Pages (`ModelPerformancePage`, `HistoricalSimulationPage`)

**Files:**
- Create: `frontend/src/pages/ModelPerformancePage.tsx`, `frontend/src/pages/HistoricalSimulationPage.tsx`
- Test: `frontend/src/__tests__/evaluationSimulationPages.test.tsx`

**Interfaces:**
- Consumes: `/models/*`, `/simulations*`
- Produces: `ModelPerformancePage` (LightGBM vs. Logistic vs. Prevalence baseline comparison on `Val-Select` and untouched `Test`, calibration reliability curve, Brier/ECE, PR/ROC, unique-drive event & lead-time metrics, global SHAP/linear coefficients) and `HistoricalSimulationPage` (retrospective vs. OOT mode banner, Play/Pause, `1x/2x/5x` speed, date scrubber, daily alert burden, lead-time histogram, censored drive counter, flagged drive inspector).

- [ ] **Step 1: Write failing Vitest tests for mode/external-metrics badges, baseline table rendering, and simulation playback scrubber**

```tsx
it('renders 3-model baseline comparison without Random Forest and scrubs simulation days', async () => {
  renderModelPerformance();
  expect(screen.getByText(/Logistic Baseline/i)).toBeInTheDocument();
  expect(screen.getByText(/Prevalence Baseline/i)).toBeInTheDocument();
  expect(screen.queryByText(/Random Forest/i)).not.toBeInTheDocument();
  renderSimulationRun({ sim_mode: 'retrospective_cohort' });
  expect(screen.getByText(/Retrospective Cohort Simulation/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /Play/i }));
});
```

- [ ] **Step 2: Run Vitest to verify fail** -> `cd frontend; npx vitest run src/__tests__/evaluationSimulationPages.test.tsx`
- [ ] **Step 3: Implement `ModelPerformancePage` and `HistoricalSimulationPage`**
- [ ] **Step 4: Run Vitest to verify pass** -> `cd frontend; npx vitest run src/__tests__/evaluationSimulationPages.test.tsx`

### Task 20 (M5.4): Data & Admin Lab Pages (`DatasetsFleetsPage`, `ModelsSettingsPage`) & Legacy Cleanup

**Files:**
- Create: `frontend/src/pages/DatasetsFleetsPage.tsx`, `frontend/src/pages/ModelsSettingsPage.tsx`
- Delete: `frontend/src/pages/MonitoringPage.tsx`, `PredictionsPage.tsx`, `DatasetsPage.tsx`, `TrainingPage.tsx`, `PerformancePage.tsx`, `AlertsPage.tsx`, `RecommendationsPage.tsx`, `ForgotPasswordPage.tsx`, `ResetPasswordPage.tsx`, `SettingsPage.tsx`, `ProfilePage.tsx`, `AboutPage.tsx` (after folding Settings/Profile/Methodology cleanly into `ModelsSettingsPage` tabs)
- Test: `frontend/src/__tests__/adminLabPages.test.tsx`

**Interfaces:**
- Consumes: `/datasets*`, `/fleets*`, `/models*`, `/admin/users*`, `/settings*`
- Produces: `DatasetsFleetsPage` (model-dev datasets vs. fleets, disk/RAM preflight cards, dual-mode split builder, zero-copy fleet linking, compaction, `409` delete protection dialog) and `ModelsSettingsPage` (training form, secure v2 `.zip` import, explicit activation with external-metrics confirmation, rollback, per-fleet threshold overrides, admin user password resets, Profile & Methodology tabs).

- [ ] **Step 1: Write failing Vitest tests for confirmed dataset delete, `409` dependency alert, and external-metrics acknowledgement checkbox before Colab activation**

```tsx
it('requires delete confirmation and external-metrics acknowledgement before activating Colab model', async () => {
  renderDatasetsFleets();
  fireEvent.click(screen.getByRole('button', { name: /Delete/i }));
  expect(screen.getByText(/Confirm Dataset Deletion/i)).toBeInTheDocument();
  renderModelsSettings({ unverifiedColabModel: true });
  const activateBtn = screen.getByRole('button', { name: /Activate on Fleet/i });
  expect(activateBtn).toBeDisabled();
  fireEvent.click(screen.getByLabelText(/I acknowledge externally supplied metrics/i));
  expect(activateBtn).toBeEnabled();
});
```

- [ ] **Step 2: Run Vitest to verify fail** -> `cd frontend; npx vitest run src/__tests__/adminLabPages.test.tsx`
- [ ] **Step 3: Implement `DatasetsFleetsPage`, `ModelsSettingsPage`, and remove superseded legacy pages**
- [ ] **Step 4: Run Vitest + TypeScript + Vite production build**
  Run: `cd frontend; npx vitest run; npx tsc --noEmit; npm run build`
  Expected: All Vitest suites PASS, `tsc --noEmit` exits 0, Vite build succeeds with code-split chunks (`< 500 kB` warning resolved or vendor-split cleanly).

**Milestone M5 Gate:** All frontend Vitest suites + `tsc --noEmit` + `npm run build` PASS.

---

## Milestone M6: Real Backblaze Benchmarks, Regression Suite & Documentation

### Task 21 (M6.1): Colab Notebook & CLI Runners Updated to Unified `app/ml` & `sentryai_artifact_v2`

**Files:**
- Modify: `scripts/colab_training_template.ipynb`, `scripts/run_pipeline.py`
- Create: `scripts/import_model.py` (replaces `scripts/import_colab_model.py`)
- Delete: `scripts/import_colab_model.py`
- Test: `backend/tests/test_colab_parity.py`

**Interfaces:**
- Consumes: `app.ml` (`features`, `targets`, `splitting`, `training`, `calibration`, `artifacts`, `verify_artifact`)
- Produces: Colab notebook executing exact same v2 preprocessing, `(t, t+H]` right-censoring exclusion, 60/10/10/20 split, calibration, F2/budget threshold optimization, and `sentryai_artifact_v2` `.zip` export; parity test proving Colab export loads and reproduces identically through `verify_artifact_subprocess`.

- [ ] **Step 1: Write failing parity test verifying Colab exported `.zip` passes `verify_artifact_subprocess` and scores identically to local training on sample Backblaze data**

```python
def test_colab_notebook_cells_export_valid_v2_bundle_matching_local_predictions(tmp_path):
    bundle_zip = run_colab_export_pipeline(sample_csv, tmp_path / "colab_model.zip")
    ver = verify_artifact_subprocess(bundle_zip)
    assert ver.technical_verified is True
    assert ver.feature_eng_version == "v2"
    np.testing.assert_allclose(colab_probs, local_probs, atol=1e-5)
```

- [ ] **Step 2: Run test to verify fail** -> `.venv\Scripts\python.exe -m pytest backend/tests/test_colab_parity.py -v`
- [ ] **Step 3: Rewrite `colab_training_template.ipynb`, `run_pipeline.py`, and `import_model.py`**
- [ ] **Step 4: Run test to verify pass** -> `.venv\Scripts\python.exe -m pytest backend/tests/test_colab_parity.py -v`

### Task 22 (M6.2): Safe Migration Execution, 25.19M-Row Q1 2024 Benchmark Harness & Documentation Update

**Files:**
- Create: `scripts/benchmark_q1_2024.py`, `backend/tests/test_e2e_integration.py`
- Modify: `README.md`, `docker-compose.yml`

**Interfaces:**
- Produces: Repeatable benchmark report measuring wall-clock time, peak worker RSS (`psutil`), disk usage, bucket count validation (`16` vs `32` vs `64` timing/RSS on subset or full Q1), single-drive Parquet query latency, 60/10/10/20 split stats, LightGBM vs. Logistic Baseline vs. Prevalence Baseline metrics on `Test`, and 90-day retrospective simulation replay on `data_Q1_2024`.

- [ ] **Step 1: Write failing full-stack E2E integration test (sample dataset -> preprocess -> split -> train -> subprocess worker -> fleet link -> partial snapshot -> score -> alert reopen -> historical simulation)**

```python
async def test_full_stack_v2_e2e_workflow(client, admin_headers, engineer_headers):
    # Upload sample -> preprocess via worker -> create 60/10/10/20 split -> train LGBM+Logistic -> verify no auto-activate
    # Link fleet zero-copy -> activate LGBM -> score -> partial snapshot -> verify alert condition/reopen -> run simulation
    assert sim_res.json()["aggregate_metrics_json"]["unique_failed_drives"] > 0
```
- [ ] **Step 2: Run full backend test suite to verify new E2E fails before final wiring fixes**
  Run: `.venv\Scripts\python.exe -m pytest backend/tests -v`
- [ ] **Step 3: Execute preflighted `scripts/migrate_v1_to_v2.py` on local `backend/data/`, run `scripts/benchmark_q1_2024.py` on `data_Q1_2024`, record measured empirical metrics in `README.md` (with zero Random Forest references), and finalize `docker-compose.yml`**
- [ ] **Step 4: Run complete verification suite**
  Run:
  - `.venv\Scripts\python.exe -m pytest backend/tests -v`
  - `ruff check backend/app scripts backend/tests`
  - `cd frontend; npx vitest run; npx tsc --noEmit; npm run build`
  Expected: 100% tests pass, zero lint/type errors, zero `pickle`/`joblib` references, and measured Q1 2024 benchmark outputs logged cleanly.

---

## Self-Review Check (Completed Against Spec)
- **Spec coverage:** Every section of [2026-12-08-sentryai-production-design.md](file:///c:/Users/adith/Documents/clg%20PROJECTS/Mini%20project/mini_project/docs/superpowers/specs/2026-12-08-sentryai-production-design.md) (path unification, Alembic, non-destructive migration, zip-bomb & precision guards, 32-bucket immutable `TelemetryStore`, per-attribute gap-bounded `ffill`, late-arrival recomputation, `(t, t+H]` right-censoring exclusion, dual-mode splitting & H-day purges, Val-Cal/Val-Select calibration & non-trivial F2/budget thresholds, LightGBM/Logistic/Prevalence baselines, zero-pickle `sentryai_artifact_v2` + subprocess verifier, atomic-claim worker with heartbeats, hardened RBAC/token versioning, operational eligibility + stale horizon + decoupled alert/recommendation lifecycle, historical simulation, 7-page React redesign, Q1 2024 benchmarking, Random Forest removal) maps to specific tasks M0.1–M6.2.
- **Type & signature consistency:** `TelemetryStore`, `SplitManifest`, `ArtifactManifestV2`, `verify_artifact_subprocess`, `BackgroundJob`, `Fleet`, `ScoringRun`, `SimulationRun` signatures align across M0–M6.
- **Review Focus coverage:** All 5 Review Focus conditions are explicitly pinned as failing tests in Tasks 6, 7, 9, 11, 15, and 16.
