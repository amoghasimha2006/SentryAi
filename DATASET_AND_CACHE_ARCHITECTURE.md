# Dataset, training history and cache architecture

## Identity and files

Uploads store managed source paths, file size, format, inspection data, a raw SHA-256 identity and a canonical content identity. A single upload’s raw identity hashes the ordered source-file SHA-256 digests. The canonical version hashes parsed cells and columns in their original order. It also retains file boundaries and reads only the selected Excel worksheet. Files with equivalent ordered parsed cells can share identity across formats, while changed observations produce distinct identities. Differences in text representation, file grouping or row order can prevent reuse. Excel parsing uses worksheet memory. CSV parsing and hashing are chunked.

Each preprocessing run records its source configuration, output paths and data-quality report. Full observations and the compact latest-per-drive file are stored as Parquet. A compact SQLite observation index is tied to each new preprocessing run. Opening a drive loads its recent history from that run’s Parquet. Reprocessing retains prior Parquet files and snapshots.

## Relationships

```text
Dataset
  DatasetProcessingRun -> Parquet and ProcessingObservation rows
  TrainingRun -> pinned DatasetProcessingRun
    LightGBM ModelVersion and/or Random Forest ModelVersion
      Evaluation metrics, confusion matrix, curves and global SHAP
      Predictions -> local SHAP
        Alerts -> resolution state and notes
        Maintenance recommendations
    Diagnostics -> failed stage, algorithm, recovery guidance and timestamp
```

SQLite foreign keys remain enabled. The startup migration adds nullable fields, new indexes and the processing observation table. Existing model and maintenance records remain in place. Historical model versions without checksums are retained for comparison. Active prediction or cache reuse requires a verified, currently managed artifact.

## Cache lookup and invalidation

The key covers parsed dataset identity, algorithm configuration, hyperparameters, horizon, preprocessing settings, feature candidates, split settings, random seed, package compatibility versions and pipeline version. A 7-day run and a 14-day run keep separate results. Force retraining creates another run and versioned artifacts without replacing earlier results.

SQLite uses an immediate write transaction around the lookup and queue insertion. A unique nullable key limits identical in-progress work. Completed hits check both artifact SHA-256 digests, saved metrics and persisted prediction counts before returning the original run. Invalid cache entries produce a regeneration message. A restart clears interrupted job keys, preserving the failed run’s history. Launch one API worker for the local setup.

React shares the current dataset, optional saved run and selected model across result views. Each change recreates the results page and isolates outstanding request state. The backend applies the same scope to queries and validates that selectors belong together. The current run can be untrained, active or failed, with an explicit option to open an older saved run.
