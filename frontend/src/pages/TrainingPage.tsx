import React, { useEffect, useState } from 'react';
import { CheckCircle2, Cpu, Play, Upload } from 'lucide-react';
import { apiRequest } from '../api/client';
import { Dataset, ModelVersion, TrainingRun } from '../types';
import { ErrorBanner, LoadingState } from '../components/StateViews';

export const TrainingPage: React.FC = () => {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<TrainingRun[]>([]);
  const [versions, setVersions] = useState<ModelVersion[]>([]);
  const [datasetId, setDatasetId] = useState<number | ''>('');
  const [horizonDays, setHorizonDays] = useState(14);
  const [valRatio, setValRatio] = useState(0.2);
  const [sampleMode, setSampleMode] = useState<string>('500000');
  const [customSampleSize, setCustomSampleSize] = useState<number>(250000);
  const [lgbmTrees, setLgbmTrees] = useState(200);
  const [rfTrees, setRfTrees] = useState(150);
  const [autoActivate, setAutoActivate] = useState(true);
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState('');

  const loadAll = async () => {
    try {
      const [dsList, runList, verList] = await Promise.all([
        apiRequest<Dataset[]>('/datasets'),
        apiRequest<TrainingRun[]>('/models/training-runs'),
        apiRequest<ModelVersion[]>('/models/versions'),
      ]);
      const ready = dsList.filter((d) => d.status === 'preprocessed');
      setDatasets(ready);
      if (!datasetId && ready.length > 0) setDatasetId(ready[0].id);
      setRuns(runList);
      setVersions(verList);
      setError('');
    } catch (err: any) {
      setError(err.message || 'Failed to load training workspace.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  useEffect(() => {
    const active = runs.some((r) => r.status === 'queued' || r.status === 'running');
    if (!active) return;
    const id = setInterval(loadAll, 1500);
    return () => clearInterval(id);
  }, [runs]);

  const handleStartTraining = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!datasetId) {
      setError('Select a preprocessed dataset first.');
      return;
    }
    setStarting(true);
    setError('');
    try {
      const maxRows =
        sampleMode === 'full'
          ? null
          : sampleMode === 'custom'
          ? customSampleSize
          : Number(sampleMode);

      await apiRequest('/models/train', {
        method: 'POST',
        body: JSON.stringify({
          dataset_id: datasetId,
          prediction_horizon_days: horizonDays,
          validation_split_ratio: valRatio,
          max_training_rows: maxRows,
          lgbm_n_estimators: lgbmTrees,
          rf_n_estimators: rfTrees,
          auto_activate_best: autoActivate,
          run_predictions_after: true,
        }),
      });
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Failed to start training.');
    } finally {
      setStarting(false);
    }
  };

  const handleActivate = async (modelId: number) => {
    try {
      await apiRequest(`/models/versions/${modelId}/activate`, { method: 'POST' });
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Failed to activate model version.');
    }
  };

  const handleImportModel = async (file: File) => {
    setError('');
    const form = new FormData();
    form.append('file', file);
    try {
      await apiRequest('/models/import?activate=true', { method: 'POST', body: form });
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Failed to import model bundle.');
    }
  };

  if (loading) return <LoadingState message="Loading Model Training Center..." />;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Model Training Center</h1>
        <p className="text-sm text-slate-400 mt-0.5">
          Train LightGBM (primary) and Random Forest (baseline) using drive-aware chronological validation to prevent data leakage.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}

      {/* Training Config Form */}
      <form onSubmit={handleStartTraining} className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
          <Cpu className="w-4 h-4 text-cyan-400" />
          Training Configuration
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-4">
          <div className="md:col-span-2">
            <label className="block text-xs text-slate-400 mb-1">Preprocessed Dataset</label>
            <select
              value={datasetId}
              onChange={(e) => setDatasetId(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            >
              {datasets.length === 0 && <option value="">No preprocessed datasets ready</option>}
              {datasets.map((d) => (
                <option key={d.id} value={d.id}>{d.name} ({d.row_count.toLocaleString()} rows)</option>
              ))}
            </select>
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Training Sample (Failure-Preserving)</label>
            <select
              value={sampleMode}
              onChange={(e) => setSampleMode(e.target.value)}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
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
                className="mt-2 w-full px-3 py-1.5 bg-[#0B1120] border border-slate-700 rounded-lg text-xs text-slate-100"
              />
            )}
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Horizon (Days)</label>
            <input
              type="number"
              min={1}
              max={90}
              value={horizonDays}
              onChange={(e) => setHorizonDays(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">LightGBM Trees</label>
            <input
              type="number"
              min={50}
              max={1000}
              value={lgbmTrees}
              onChange={(e) => setLgbmTrees(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Random Forest Trees</label>
            <input
              type="number"
              min={50}
              max={500}
              value={rfTrees}
              onChange={(e) => setRfTrees(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-4 pt-2">
          <div className="flex items-center gap-4 text-xs text-slate-300">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={autoActivate}
                onChange={(e) => setAutoActivate(e.target.checked)}
                className="rounded border-slate-700 bg-[#0B1120] text-cyan-500"
              />
              Auto-activate best model &amp; score drives after training
            </label>
            <span className="text-slate-500">Val split: {(valRatio * 100).toFixed(0)}%</span>
          </div>

          <div className="flex items-center gap-3">
            <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200 cursor-pointer">
              <Upload className="w-3.5 h-3.5" />
              <span>Import Colab .joblib</span>
              <input
                type="file"
                accept=".joblib"
                className="hidden"
                onChange={(e) => e.target.files?.[0] && handleImportModel(e.target.files[0])}
              />
            </label>
            <button
              type="submit"
              disabled={!datasetId || starting}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-semibold"
            >
              <Play className="w-4 h-4" />
              <span>{starting ? 'Starting...' : 'Train LightGBM + Random Forest'}</span>
            </button>
          </div>
        </div>
      </form>

      {/* Training Runs History */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">Training History</h2>
        {runs.length === 0 ? (
          <p className="text-sm text-slate-400">No training runs executed yet.</p>
        ) : (
          <div className="space-y-3">
            {runs.map((r) => (
              <div key={r.id} className="bg-[#0B1120] border border-slate-800 rounded-lg p-4 space-y-2">
                <div className="flex items-center justify-between flex-wrap gap-2">
                  <div className="flex items-center gap-3">
                    <span className="text-xs font-mono text-slate-400">Run #{r.id}</span>
                    <span className="text-xs font-semibold uppercase text-cyan-300">{r.status}</span>
                    {r.recommended_algorithm && (
                      <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 text-xs font-semibold">
                        Recommended: {r.recommended_algorithm.toUpperCase()}
                      </span>
                    )}
                  </div>
                  <span className="text-xs text-slate-500">{new Date(r.started_at).toLocaleString()}</span>
                </div>
                {(r.status === 'running' || r.status === 'queued') && (
                  <div>
                    <p className="text-xs text-slate-300 mb-1">{r.current_stage} ({r.progress_pct}%)</p>
                    <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden">
                      <div className="h-full bg-cyan-500 transition-all" style={{ width: `${r.progress_pct}%` }} />
                    </div>
                  </div>
                )}
                {r.comparison_summary_json?.sampling_summary && (
                  <p className="text-[11px] text-slate-400 font-mono">
                    Training Sample: {r.comparison_summary_json.sampling_summary.selected_training_records?.toLocaleString()} / {r.comparison_summary_json.sampling_summary.total_records?.toLocaleString()} rows •{' '}
                    Healthy: {r.comparison_summary_json.sampling_summary.healthy_records?.toLocaleString()} •{' '}
                    Failed: {r.comparison_summary_json.sampling_summary.failed_records?.toLocaleString()} ({r.comparison_summary_json.sampling_summary.failure_percentage}%)
                  </p>
                )}
                {r.comparison_summary_json?.selection_rationale && (
                  <p className="text-xs text-slate-300">{r.comparison_summary_json.selection_rationale}</p>
                )}
                {r.error_message && <p className="text-xs text-rose-400">{r.error_message}</p>}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Saved Model Versions */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
        <h2 className="text-sm font-semibold text-slate-200">Saved Model Versions</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#0B1120] text-slate-400 uppercase">
              <tr>
                <th className="px-3 py-2.5">Model</th>
                <th className="px-3 py-2.5">Algorithm</th>
                <th className="px-3 py-2.5">PR-AUC</th>
                <th className="px-3 py-2.5">ROC-AUC</th>
                <th className="px-3 py-2.5">Recall</th>
                <th className="px-3 py-2.5">Precision</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800">
              {versions.map((v) => (
                <tr key={v.id}>
                  <td className="px-3 py-2.5 font-medium text-slate-200">{v.name}</td>
                  <td className="px-3 py-2.5 uppercase text-cyan-300">{v.algorithm}</td>
                  <td className="px-3 py-2.5 font-mono">{((v.metrics_json?.pr_auc || 0) * 100).toFixed(2)}%</td>
                  <td className="px-3 py-2.5 font-mono">{((v.metrics_json?.roc_auc || 0) * 100).toFixed(2)}%</td>
                  <td className="px-3 py-2.5 font-mono">{((v.metrics_json?.recall || 0) * 100).toFixed(2)}%</td>
                  <td className="px-3 py-2.5 font-mono">{((v.metrics_json?.precision || 0) * 100).toFixed(2)}%</td>
                  <td className="px-3 py-2.5">
                    {v.is_active ? (
                      <span className="inline-flex items-center gap-1 text-emerald-400 font-semibold">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Active
                      </span>
                    ) : (
                      <span className="text-slate-400">Archived</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    {!v.is_active && (
                      <button
                        onClick={() => handleActivate(v.id)}
                        className="px-2.5 py-1 rounded bg-slate-800 hover:bg-cyan-600 text-slate-200 font-medium"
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
