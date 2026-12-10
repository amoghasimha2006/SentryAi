# SentryAI audit and fixes

| Finding | Change |
| --- | --- |
| Dashboard, model versions, predictions and maintenance pages could combine datasets or training runs | The application has a shared dataset, run and model selector. APIs validate membership and scope downstream queries. Selecting an untrained or failed run produces an empty result state with its status. |
| A repeated upload or training request could perform the same work again | Dataset content is fingerprinted. Compatible completed runs are loaded from SQLite after checking both model files and persisted results. A SQLite transaction and unique job key coalesce concurrent starts. Force retraining keeps earlier runs. |
| Processing overwrote the dataset’s Parquet file and shared drive snapshot | New preprocessing runs get immutable Parquet paths and their own compact inventory in SQLite. Restored drive details and trends read the original run’s data. |
| Evaluation could count same-day failures and incomplete follow-up as labeled training observations | Future-window labeling, three-way disjoint drive cohorts where supported, train-only feature selection and imputation, and validation-based thresholds are used. Both models report genuine metrics and the majority baseline. |
| The application could display feature importance as SHAP, and upload code deserialized external model files | SHAP outputs come from the saved estimator. The drive detail view can compute and persist a missing local explanation. The web and CLI external serialized-model import paths are disabled. Managed model artifacts have SHA-256 checksums. |
| A model failure could hide the other model, and clients saw implementation details | Per-model diagnostics and publish transactions retain good results. User-facing summaries give recovery steps, while technical details stay in backend logs. |

The main changes are in `backend/app/api/result_scope.py`, `backend/app/api/v1/`, `backend/app/db/`, `backend/app/ml/`, `backend/app/services/`, and `frontend/src/context/ResultScope.tsx` and its pages. The four regression, workflow, migration and pipeline tests cover the new behavior alongside the existing backend suite.

## Verification

- The backend suite exercised real LightGBM and Random Forest fitting, canonical uploads, cache reuse without starting another worker, concurrent starts, independent datasets, history, invalid input, single-class rejection, horizon changes, forced retraining, a partial failure, corrupt-artifact handling and scoped alerts.
- React compiled and built with Vite. Headless Edge held a completed response for Fleet B, switched back to Fleet A, and released the delayed response while Fleet A remained visible. Edge also opened scoped model performance and dataset history.
- Live FastAPI and Vite ran against an isolated SQLite database. Restarting the API preserved the saved fitting result and a resolved alert’s maintenance note. The experiment’s artifacts were used to independently recompute the held-out metrics.

## Scope and limits

- The demo uses one API process and one shared authenticated workspace. Jobs interrupted by a restart are recorded as failed. A multi-worker deployment would need a shared worker lease or external job manager.
- The large Backblaze quarter was inspected through existing SQLite records. Its model was not retrained during this audit. The reported corrected experiment uses generated telemetry.
- Drive snapshots retain the historical preprocessing inputs for new runs. Older rows remain available, and rebuilding those evaluations requires preprocessing and training with the updated pipeline.
- Full calendar separation depends on the data. Drive cohorts remain disjoint even when their calendar dates overlap. Files supplied in an order that reverses a drive’s chronology across chunks use base SMART features instead of mixing time sequences.
- Dataset deletion requires confirmation. Datasets with saved training history are retained to preserve their results and maintenance notes. Uploaded source files and artifacts are retained.
