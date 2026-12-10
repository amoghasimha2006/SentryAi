# SentryAI ML evaluation

## The reported 99.4%

The original code could label the recorded failure date as an advance warning and assume healthy follow-up where the source stopped reporting. It sampled rows before splitting, selected features using data from both cohorts, and could fall back to a row-level split. A high headline accuracy can also come from the healthy majority alone.

A read-only inspection of the existing SQLite model records did not reproduce an exact 99.4% entry. Its historical Backblaze Q1 2024 runs stored 96.27% accuracy and 18.19% recall for LightGBM and 96.94% accuracy and 14.91% recall for Random Forest. Their stored confusion matrices contained 121,564 negative and 2,804 positive validation observations. An always-negative classifier would have achieved 97.75% accuracy on those stored labels while recalling none of the positives. Those historical results do not establish advance-warning accuracy under the corrected label rule.

## Corrected experiment

The live verification used the application’s deterministic generated fleet with seed 42, 120 drives, 18 observed failures and 3,471 observations. Four other drives had simulated SMART degradation near the end of the source period without a confirmed failure. Both models used 50 trees and a 14-day horizon. These are actual model results on generated telemetry.

A row at day *t* is positive when a confirmed failure occurs after *t* and by *t* plus 14 days. A row is negative when the drive was at risk at *t*, there is no failure in that window, and the dataset contains an observation for the same drive on or after the window boundary. Rows with incomplete follow-up or a failure on the observation day are unlabeled. Post-failure rows are removed. The dataset had 252 positive, 1,773 negative and 1,446 unlabeled rows. Confirmed failures remain visible as observed incidents.

| Cohort | Drives | Observations | Positive | Negative |
| --- | ---: | ---: | ---: | ---: |
| Training | 77 | 1,271 | 154 | 1,117 |
| Selection validation | 19 | 327 | 42 | 285 |
| Untouched test | 24 | 427 | 56 | 371 |

The seed controls any training-only sampling and model fitting. The cohorts use disjoint serial numbers and are ordered by the last labeled observation within each outcome group. Calendar dates overlap in this fixture. The same test observations are used for both estimators. Serial numbers, failure flags, dates and follow-up metadata are excluded from the model inputs. Current and past SMART measurements, drive model and varying capacity can be used. The imputer and feature selector fit on training data.

LightGBM used a positive-class weight and Random Forest used balanced class weights. Validation selected model and decision thresholds. High risk uses the highest validation F1 with fewer false positives as the first tie-breaker. Medium risk uses a lower validated grid cutoff. The default model is selected by validation average precision, then validation recall. Model scores are uncalibrated. For smaller cohorts without a separate test, the app labels results as selection validation.

## Independently recomputed test results

| Metric | Majority baseline | LightGBM | Random Forest |
| --- | ---: | ---: | ---: |
| Accuracy | 86.89% | 96.72% | 96.96% |
| Balanced accuracy | 50.00% | 87.50% | 89.91% |
| Precision | Unavailable | 100.00% | 95.74% |
| Failure recall | 0.00% | 75.00% | 80.36% |
| F1 | 0.00% | 85.71% | 87.38% |
| ROC-AUC | Unavailable | 0.9156 | 0.9410 |
| Average precision | Unavailable | 0.8476 | 0.8767 |
| Specificity | 100.00% | 100.00% | 99.46% |
| False-positive rate | 0.00% | 0.00% | 0.54% |
| High-risk cutoff | Unavailable | 65/100 | 50/100 |

| Model | True negatives | False positives | False negatives | True positives |
| --- | ---: | ---: | ---: | ---: |
| LightGBM | 371 | 0 | 14 | 42 |
| Random Forest | 369 | 2 | 11 | 45 |

Random Forest was selected because its validation average precision was 0.8809 versus 0.8568 for LightGBM. The test confusion matrix says it caught 45 of 56 positive observations and flagged two of 371 negatives. These counts describe observations rather than distinct drives. They support a college demonstration of the evaluation method. Performance on future physical fleets remains unmeasured.

To reproduce, load the built-in sample, preprocess with the defaults, set each model to 50 trees, and train at a 14-day horizon with a 20% cohort holdout. `backend/tests/test_ml_pipeline.py` independently reconstructs the held-out cohort and recomputes metrics from the locally produced artifacts.
