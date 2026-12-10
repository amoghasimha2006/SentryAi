# SentryAI new-user and viva guide

SentryAI uses historical hard-drive health readings to rank drives by failure risk and help a storage team decide what to inspect first. It compares two machine-learning algorithms, shows how well they detect recorded failures, and explains individual scores.

**The workflow**   Datasets → Preprocess → Training → Model performance → Predictions and Drives → Alerts and Maintenance

**A 20-second opening for your viva**

> We upload historical Backblaze drive readings, clean them, and train LightGBM and Random Forest to identify drives that may fail within a chosen window. We compare both models on separate evaluation data, then show which drives need attention, what readings influenced each score, and how the operator can act on it.

## Start locally

Install the backend requirements and run FastAPI from the repository root in one terminal. In another, install the frontend dependencies and start Vite.

```powershell
python -m pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

```powershell
cd frontend
npm install
npm run dev
```

Open [SentryAI](http://127.0.0.1:5173) or use the URL Vite prints. Sign in with an existing account or register a local account. If you already have your project running with the uploaded Q1 dataset, use that instance.

## Choose the results you want to see

Use the header selectors to choose a **Dataset**, a **Training run**, and a **Model** where available. A training run records one execution with its settings. The model selector lets you inspect either algorithm's saved results for that run. Check these selectors first when switching pages or when results look empty. **API connected** means the website can reach its backend. All drive readings in this demo come from historical files.

## 1. Datasets — see and prepare the data

| Feature | How to use it and what to say |
| --- | --- |
| **Browse Dataset Files** or drag and drop | Upload a Backblaze ZIP with daily CSVs, or choose CSV, compressed CSV or Excel files. Give the dataset a clear name and optionally add source notes. The required fields are the observation date, drive serial number, failure indicator and usable SMART readings. |
| **Upload progress** | After the browser sends the bytes, the server still has to extract and validate the archive. Wait for the dataset to appear as **Uploaded**. |
| **Preview** | Page through real rows. A row is one observation of a drive. The same serial number appears on multiple dates. |
| **Column Health** | See which columns identify the drive, supply model inputs, or record the outcome. Check column types and missing values. |
| **Dataset History** | Find earlier uploads, filter by status, and use **Training history** to revisit saved runs. Extracted CSV names, row counts and schema status help establish what was imported. |
| **Preprocess** | Clean and prepare the data for training. **Deduplicate** treats the same serial number and date as a duplicate. Train-split median imputation fills missing inputs using statistics fitted on training data. The other choices let you fill with zero, carry earlier drive readings forward within processing chunks, or drop affected rows. |
| **Chunk size and RAM warning** | Chunk size is how many rows preprocessing reads at a time. A low-RAM setting of **50,000 rows per chunk** is a sensible starting point on your machine. A large ZIP can be successfully uploaded even when the full table would exceed available memory. |
| **Reuse and removal** | SentryAI checks a content fingerprint to recognize matching uploads. Use the trash button only when you intend to remove a dataset. The built-in **Load sample data** option provides a generated example. For your viva, use your actual Backblaze data. |

**Your dataset example.** The `data_Q1_2024` upload shown in your screenshot contained 91 daily CSVs, about 25.2 million observations, and 978 drives with a recorded failure. Explain that the **Healthy Drives** summary counts drives with no recorded failure in that dataset period. The screenshot showed a successful upload and a RAM warning, with zero training runs at that point.

## 2. Training — build, reuse or activate a model

- **Train LightGBM + Random Forest** fits both algorithms on the selected preprocessed dataset. LightGBM builds trees in sequence to improve earlier predictions. Random Forest combines many trees trained with variation in their data and inputs.
- **Horizon (Days)** defines the future window. With 14 days, an eligible reading is labeled positive if the drive fails during the next 14 days. A reading with insufficient follow-up and no observed failure is excluded from this labeling.
- **Training size** controls how many training observations are used. For your machine, **100,000 records** is a starting point when RAM is tight. This setting samples the training portion with failure preservation. Evaluation has its own memory needs. If the full-quarter run exceeds the machine's available memory, a shorter multi-week period of real Backblaze data with enough failed drives is a practical demo dataset.
- **Tree counts** control the number of trees for each algorithm. More trees generally take longer to train. **Holdout** sets how much data to reserve for evaluation. Splitting by drive keeps observations of the same drive from leaking between training and evaluation.
- **Activate the recommended model** makes the recommended model active for the dataset after training. **Training history** shows progress and past runs. **Saved Model Versions** lists individual model versions and lets you activate one.
- Matching dataset content and training settings can reuse saved results. **Force retrain** deliberately creates a new run. Several saved entries can all be versions of the same two algorithms.

## 3. Model performance — show how you checked the models

Start with **average precision**, **recall**, and the **confusion matrix** for the selected run. Failure is rare, so a baseline that always predicts the majority class can appear accurate while detecting few or no failures. Where both evaluation sets are shown, explain that validation guides model selection and the held-out test estimates performance on separate data.

| What you see | How to explain it |
| --- | --- |
| **Precision** | Of the observations flagged as likely failures, how many were actually followed by a failure within the horizon? |
| **Recall** | Of the actual positive observations, how many did the model flag? Higher recall means fewer missed warnings. |
| **Accuracy, balanced accuracy and F1** | Accuracy counts all correct decisions. Balanced accuracy gives the two classes equal weight. F1 summarizes the trade-off between precision and recall. |
| **Confusion matrix and false-positive rate** | True positives are correctly flagged failure observations. False positives are false alarms. False negatives are missed warnings. True negatives are correctly unflagged observations. The false-positive rate is the share of actual negatives that were incorrectly flagged. These are counts of evaluated observations, which can include multiple rows per drive. |
| **Precision–recall curve and average precision** | The curve shows how catching more failures can change the accuracy of the flags as the cutoff moves. Average precision summarizes how well the model ranks positives in this rare-event setting. |
| **ROC curve and ROC-AUC** | Compare the share of failures caught with the false-alarm rate across cutoffs. ROC-AUC summarizes how well positives are ranked above negatives. |
| **Global SHAP feature importance** | See which inputs had the most influence across evaluated readings. For example, the chart might rank sector-related SMART attributes highly in a particular run. Read the actual chart to see what mattered. |

Use the numbers from the selected run during your viva. The [evaluation report](ML_EVALUATION_REPORT.md) describes a separate generated-sample experiment, so its scores belong to that experiment.

## 4. Monitor and act

| Page | What to click and what it tells you |
| --- | --- |
| **Overview** | Start with records analyzed, unique drives, high-risk drives and average precision. **Observed failures over time** counts recorded historical failures by date. **Predicted fleet risk** groups drives scored by the model. **Risk by drive model** groups these scores by HDD hardware model. The lower panels show common model inputs and compare the two algorithms where results are available. |
| **Drives** | Search by serial number or hardware model, filter by risk, and open a drive. This is where you go when you know which disk you want to inspect. |
| **Drive details** | Open a serial number to see its hardware details, risk assessment, latest SMART readings, temperature and sector-count history, and any linked alerts or maintenance action. **Why this score?** explains what moved the score for this drive. |
| **Predictions** | Choose **Score selected model** if the chosen model needs to produce scores. Filter by Low, Medium or High and expand **Score explanation**. The 0–100 score is an uncalibrated risk ranking for the chosen horizon. A score of 80 should be presented as a higher-priority score, with no literal 80% probability attached. |
| **Alerts** | High-risk scores can generate alerts when the policy is enabled. Filter by status. **Acknowledge** records that someone has seen the alert. **Mark Resolved** opens a form for an inspection note. **Resolve alert** saves the note, and **Reopen** puts a resolved alert back into the workflow. |
| **Maintenance** | Filter recommendations by priority. Read **Recommendation rationale** for the reason behind a suggested action, use **Inspect Drive** to review the evidence, and click **Complete** to record that the action was handled. Alert status tracks the warning, while maintenance status tracks the work. |

**How to explain one prediction.** “SMART collects health indicators such as reallocated sectors, pending sectors and temperature. Here the observed value is the reading itself. The signed SHAP value estimates how that input moved this model's score. Positive contributions raise it and negative contributions lower it. This helps prioritize inspection. Determining the physical cause requires checking the drive.”

## 5. Account and configuration

| Page | What it does |
| --- | --- |
| **Sign in / Register / Forgot password** | Create or access a local account. Password recovery starts from **Forgot password** and uses the reset flow. **Sign out** ends the session. |
| **Profile** | Update account details or change the password from the account menu. |
| **Settings** | Save operational Medium and High thresholds, a configured horizon, and rules for automatic alerts and duplicate suppression. Use the horizon shown on the selected run when explaining existing results. |
| **About** | Find the built-in explanation of predictive maintenance, SMART, leakage prevention and model comparison, with links to the main demo pages. |

## A five-minute classroom walkthrough

1. **Datasets.** Open `data_Q1_2024`. Show one row in **Preview**, explain that it is one drive observation, then point out the row count and **Column Health**. Explain what **Preprocess** does.
2. **Training.** Open a completed run on your actual data if you have one ready. Point out the 14-day horizon, the two algorithms, and **Training history**. If a run is still pending, show its real status.
3. **Model performance.** Show the baseline, compare average precision and recall, then use the confusion matrix to explain one missed warning or false alarm if the selected run has one.
4. **Predictions → Drive details.** Pick a scored drive, expand **Score explanation**, and point out one SMART reading that moved the score. Compare its prediction with its historical readings.
5. **Alerts → Maintenance.** Show how a high-risk prediction can lead to an alert, an inspection, and a recorded action. Finish on **Overview** to recap the fleet-level picture.

Prepare the run and scores before class if you can. With upload only, the data-quality screens still work, while model metrics, scores and related alerts need the later stages of the workflow.

### Likely viva questions

- **Why use two models?** Comparing two different tree-based approaches on the same evaluation setup gives us evidence for which one handles rare failures better.
- **Why is accuracy alone weak here?** Most observations are negative. A model can classify nearly all of those correctly while missing the failures we care about.
- **How do you prevent data leakage?** We keep drives separate between training and evaluation, construct features from available historical readings, and fit preprocessing statistics on the training split.
- **Is this live monitoring?** This project demonstrates historical replay. The date in the reading tells you when it was observed. The prediction estimates risk from that data, and the maintenance workflow records how someone would respond.
