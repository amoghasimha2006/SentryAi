import React, { useState } from 'react';
import { CheckCircle2, Cpu, Play } from 'lucide-react';
import { apiRequest } from '../api/client';
import { useResultScope } from '../context/ResultScope';
import { Link } from 'react-router-dom';
import { TrainingRun } from '../types';
import { ErrorBanner } from '../components/StateViews';
import { trainingDataWarning } from '../trainingEligibility';
import { averagePrecision } from '../modelMetrics';

export const TrainingPage: React.FC = () => {
  const scope = useResultScope();
  const { dataset, runs, run } = scope;
  const datasetId = dataset?.id;
  const versions = [run?.lgbm_model, run?.rf_model].filter(model => model != null);
  const [force, setForce] = useState(false);
  const [notice, setNotice] = useState('');
  const pct = (value?: number | null) => value == null ? 'Unavailable' : (100 * value).toFixed(2) + '%';
  const [horizonDays, setHorizonDays] = useState(14);
  const [valRatio, setValRatio] = useState(0.2);
  const [sampleMode, setSampleMode] = useState<string>('500000');
  const [customSampleSize, setCustomSampleSize] = useState<number>(250000);
  const [lgbmTrees, setLgbmTrees] = useState(200);
  const [rfTrees, setRfTrees] = useState(150);
  const [autoActivate, setAutoActivate] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState('');
  const eligibilityWarning = trainingDataWarning(dataset?.latest_processing_run, horizonDays);

  const handleStartTraining = async (e: React.FormEvent) => {
    e.preventDefault();
    if (eligibilityWarning) return;
    if (!datasetId || dataset?.status !== 'preprocessed') {
      setError('Select a preprocessed dataset first.');
      return;
    }
    setStarting(true);
    setNotice('');
    setError('');
    try {
      const maxRows =
        sampleMode === 'full'
          ? null
          : sampleMode === 'custom'
          ? customSampleSize
          : Number(sampleMode);

      const result = await apiRequest<TrainingRun>('/models/train', {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: datasetId,
          force_retrain: force,
          prediction_horizon_days: horizonDays,
          validation_split_ratio: valRatio,
          max_training_rows: maxRows,
          lgbm_n_estimators: lgbmTrees,
          rf_n_estimators: rfTrees,
          auto_activate_best: autoActivate,
          run_predictions_after: true,
        }),
      });
      scope.selectRun(datasetId, result.id);
      scope.refresh();
      if (result.cache_hit) setNotice('Loaded existing training results. No retraining was required.');
    } catch (err: any) {
      setError(err.message || 'Failed to start training.');
    } finally {
      setStarting(false);
    }
  };

  const handleActivate = async (modelId: number) => {
    try {
      await apiRequest(`/models/versions/${modelId}/activate`, { method: 'POST' });
      scope.refresh();
    } catch (err: any) {
      setError(err.message || 'Failed to activate model version.');
    }
  };

  return (
    <div className="page training-page">
      <div>
        <h1 className="text-2xl font-bold text-slate-900">Model training</h1>
        <p className="text-sm text-slate-600 mt-0.5">
          Train LightGBM (primary) and Random Forest (baseline) and evaluate both against the same held-out drives.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}
      {notice && <p role="status" className="rounded-lg bg-emerald-500/10 p-3 text-emerald-800">{notice}</p>}
      {dataset?.status !== 'preprocessed' && <p className="text-sm text-slate-700">Prepare this dataset on the <Link className="text-blue-800" to="/datasets">Datasets page</Link> before training.</p>}
      {dataset?.status === 'preprocessed' && eligibilityWarning && (
        <p id="training-data-warning" className="notice">{eligibilityWarning}</p>
      )}

      <div className="training-layout">
      <form onSubmit={handleStartTraining} className="surface p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-800 flex items-center gap-2">
          <Cpu className="w-4 h-4 text-blue-700" />
          Training Configuration
        </h2>
        <div className="training-fields">
          <div>
            <label htmlFor="training-sample" className="block text-xs text-slate-600 mb-1">Training Sample (Failure-Preserving)</label>
            <select
              id="training-sample"
              value={sampleMode}
              onChange={(e) => setSampleMode(e.target.value)}
              className="select-control w-full"
            >
              <option value="100000">100,000 records</option>
              <option value="500000">500,000 records (Recommended)</option>
              <option value="1000000">1,000,000 records</option>
              <option value="custom">Custom count</option>
              <option value="full">Full dataset (RAM checked)</option>
            </select>
            {sampleMode === 'custom' && (
              <input
                type="number"
                min={1000}
                max={30000000}
                value={customSampleSize}
                onChange={(e) => setCustomSampleSize(Number(e.target.value))}
                className="mt-2 w-full px-3 py-1.5 bg-slate-50 border border-slate-300 rounded-lg text-xs text-slate-900"
              />
            )}
          </div>
          <div>
            <label className="block text-xs text-slate-600 mb-1">Horizon (Days)</label>
            <input
              type="number"
              min={1}
              max={90}
              value={horizonDays}
              onChange={(e) => setHorizonDays(Number(e.target.value))}
              className="w-full px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-600 mb-1">LightGBM Trees</label>
            <input
              type="number"
              min={50}
              max={1000}
              value={lgbmTrees}
              onChange={(e) => setLgbmTrees(Number(e.target.value))}
              className="w-full px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-600 mb-1">Random Forest Trees</label>
            <input
              type="number"
              min={50}
              max={500}
              value={rfTrees}
              onChange={(e) => setRfTrees(Number(e.target.value))}
              className="w-full px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 pt-2">
          <div className="flex items-center gap-4 text-xs text-slate-700">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={autoActivate}
                onChange={(e) => setAutoActivate(e.target.checked)}
                className="rounded border-slate-300 bg-slate-50 text-blue-700"
              />
              Activate the recommended model for this dataset
            </label>
            <label className="flex items-center gap-2">Holdout
              <select className="select-control select-control--compact" value={valRatio} onChange={event => setValRatio(Number(event.target.value))}>
                <option value={0.2}>20%</option><option value={0.3}>30%</option>
              </select>
            </label>
          </div>

          <div className="flex items-center gap-3">
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input type="checkbox" checked={force} onChange={event => setForce(event.target.checked)} />
              Force retrain
            </label>
            <button
              type="submit"
              aria-describedby={eligibilityWarning ? 'training-data-warning' : undefined}
              disabled={dataset?.status !== 'preprocessed' || Boolean(eligibilityWarning) || starting || runs.some(item => ['queued', 'running'].includes(item.status))}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-blue-700 hover:bg-blue-800 disabled:opacity-50 text-white text-xs font-semibold"
            >
              <Play className="w-4 h-4" />
              <span>{starting ? 'Starting...' : 'Train LightGBM + Random Forest'}</span>
            </button>
          </div>
        </div>
      </form>

      {/* Training Runs History */}
      <section className="surface p-5 space-y-3">
        <h2 className="text-sm font-semibold text-slate-800">Training history</h2>
        {runs.length === 0 ? (
          <p className="text-sm text-slate-600">No training runs executed yet.</p>
        ) : (
          <div className="run-list">
            {runs.map((r) => (
              <div key={r.id} className="run-entry">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-mono text-slate-600">Run #{r.id}</span>
                    <span className="text-xs font-semibold uppercase text-blue-800">{r.status}</span>
                    {r.recommended_algorithm && (
                      <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-800 text-xs font-semibold">
                        Recommended: {r.recommended_algorithm.toUpperCase()}
                      </span>
                    )}
                  </div>
                  <span className="text-xs text-slate-600">{new Date(r.started_at).toLocaleString()}</span>
                </div>
                {(r.status === 'running' || r.status === 'queued') && (
                  <div>
                    <p role="status" className="text-xs text-slate-700">{r.current_stage}</p>
                  </div>
                )}
                {r.comparison_summary_json?.sampling_summary && (
                  <p className="text-[11px] text-slate-600 font-mono">
                    Training Sample: {r.comparison_summary_json.sampling_summary.selected_training_records?.toLocaleString()} / {r.comparison_summary_json.sampling_summary.total_records?.toLocaleString()} rows •{' '}
                    Healthy: {r.comparison_summary_json.sampling_summary.healthy_records?.toLocaleString()} •{' '}
                    Failed: {r.comparison_summary_json.sampling_summary.failed_records?.toLocaleString()}
                  </p>
                )}
                {r.comparison_summary_json?.selection_rationale && (
                  <p className="text-xs text-slate-700">{r.comparison_summary_json.selection_rationale}</p>
                )}
                {r.diagnostics?.map((diagnostic, index) => <p className="text-xs text-amber-900" key={index}>
                  {diagnostic.message} {diagnostic.suggested_action}
                </p>)}
                {r.error_message && !r.diagnostics?.length && <p className="text-xs text-rose-800">{r.error_message}</p>}
                {['completed', 'partially_failed'].includes(r.status) && <Link to="/performance"
                  className="text-xs text-blue-800" onClick={() => scope.selectRun(r.dataset_id, r.id)}>View saved comparison</Link>}
              </div>
            ))}
          </div>
        )}
      </section>
      </div>

      {/* Saved Model Versions */}
      <div className="surface p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-800">Saved Model Versions</h2>
        <div className="table-frame">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-slate-600 uppercase">
              <tr>
                <th className="px-3 py-2.5">Model</th>
                <th className="px-3 py-2.5">Algorithm</th>
                <th className="px-3 py-2.5">Average precision</th>
                <th className="px-3 py-2.5">ROC-AUC</th>
                <th className="px-3 py-2.5">Recall</th>
                <th className="px-3 py-2.5">Precision</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200">
              {versions.map((v) => (
                <tr key={v.id}>
                  <td className="px-3 py-2.5 font-medium text-slate-800">{v.name}</td>
                  <td className="px-3 py-2.5 uppercase text-blue-800">{v.algorithm}</td>
                  <td className="px-3 py-2.5 font-mono">{pct(averagePrecision(v.metrics_json))}</td>
                  <td className="px-3 py-2.5 font-mono">{pct(v.metrics_json?.roc_auc)}</td>
                  <td className="px-3 py-2.5 font-mono">{pct(v.metrics_json?.recall)}</td>
                  <td className="px-3 py-2.5 font-mono">{pct(v.metrics_json?.precision)}</td>
                  <td className="px-3 py-2.5">
                    {v.is_active ? (
                      <span className="inline-flex items-center gap-1 text-emerald-800 font-semibold">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Active
                      </span>
                    ) : (
                      <span className="text-slate-600">Archived</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    {!v.is_active && (
                      <button
                        onClick={() => handleActivate(v.id)}
                        className="px-2.5 py-1 rounded bg-slate-100 hover:bg-blue-100 text-slate-800 font-medium"
                      >
                        Activate
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
