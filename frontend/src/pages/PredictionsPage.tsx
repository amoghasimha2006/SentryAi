import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Play, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api/client';
import { Dataset } from '../types';
import { RiskBadge } from '../components/RiskBadge';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

export const PredictionsPage: React.FC = () => {
  const [predictions, setPredictions] = useState<any[]>([]);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [selectedDatasetId, setSelectedDatasetId] = useState<number | ''>('');
  const [riskFilter, setRiskFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const loadData = async () => {
    setLoading(true);
    try {
      const [preds, dsList] = await Promise.all([
        apiRequest<any[]>(`/predictions${riskFilter ? `?risk_category=${riskFilter}` : ''}`),
        apiRequest<Dataset[]>('/datasets'),
      ]);
      setPredictions(preds);
      const preprocessed = dsList.filter((d) => d.status === 'preprocessed');
      setDatasets(preprocessed);
      if (!selectedDatasetId && preprocessed.length > 0) {
        setSelectedDatasetId(preprocessed[0].id);
      }
      setError('');
    } catch (err: any) {
      setError(err.message || 'Failed to load predictions.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [riskFilter]);

  const handleRunPredictions = async () => {
    if (!selectedDatasetId) return;
    setRunning(true);
    setError('');
    setMessage('');
    try {
      const res = await apiRequest<any>(`/predictions/run/${selectedDatasetId}`, { method: 'POST' });
      setMessage(
        `Scored ${res.predictions_created} drives using ${res.model_name}. Generated ${res.alerts_created} new alerts and ${res.recommendations_created} recommendations.`
      );
      await loadData();
    } catch (err: any) {
      setError(err.message || 'Failed to run batch predictions.');
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-white">Failure Predictions</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Probabilistic HDD failure risk scores (0–100) with SHAP feature attributions. Not guaranteed failure dates.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={selectedDatasetId}
            onChange={(e) => setSelectedDatasetId(Number(e.target.value))}
            className="px-3 py-2 bg-[#111827] border border-slate-700 rounded-lg text-xs text-slate-200"
          >
            {datasets.length === 0 && <option value="">No preprocessed dataset</option>}
            {datasets.map((d) => (
              <option key={d.id} value={d.id}>{d.name}</option>
            ))}
          </select>
          <button
            disabled={!selectedDatasetId || running}
            onClick={handleRunPredictions}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-semibold"
          >
            {running ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            <span>{running ? 'Scoring...' : 'Run Active Model'}</span>
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error} />}
      {message && (
        <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-sm">
          {message}
        </div>
      )}

      <div className="flex items-center gap-2">
        {['', 'HIGH', 'MEDIUM', 'LOW'].map((cat) => (
          <button
            key={cat || 'ALL'}
            onClick={() => setRiskFilter(cat)}
            className={`px-3 py-1.5 rounded-lg text-xs font-medium border transition-colors ${
              riskFilter === cat
                ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-300'
                : 'bg-[#111827] border-slate-800 text-slate-400 hover:text-slate-200'
            }`}
          >
            {cat || 'All Risks'}
          </button>
        ))}
      </div>

      {loading ? (
        <LoadingState message="Loading drive predictions..." />
      ) : predictions.length === 0 ? (
        <EmptyState
          title="No Predictions Available"
          description="Preprocess a dataset, train a model, and run predictions to view drive-level failure probabilities."
        />
      ) : (
        <div className="space-y-3">
          {predictions.map((p) => (
            <div
              key={p.id}
              className="bg-[#111827] border border-slate-800 rounded-xl p-4 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
            >
              <div className="space-y-1.5">
                <div className="flex items-center gap-3 flex-wrap">
                  <Link
                    to={`/drives/${encodeURIComponent(p.serial_number)}`}
                    className="font-mono text-sm font-bold text-cyan-300 hover:underline"
                  >
                    {p.serial_number}
                  </Link>
                  <span className="text-xs text-slate-400">{p.model}</span>
                  <RiskBadge category={p.risk_category} score={p.risk_score} />
                </div>
                <p className="text-xs text-slate-300">{p.explanation_text}</p>
                <div className="flex flex-wrap gap-2 pt-1">
                  {(p.top_contributing_features || []).slice(0, 4).map((f: any) => (
                    <span
                      key={f.feature}
                      className="px-2 py-0.5 rounded bg-[#0B1120] border border-slate-800 text-[11px] text-slate-300 font-mono"
                    >
                      {f.feature}: {f.observed_value ?? 'N/A'} (SHAP {f.shap_value >= 0 ? '+' : ''}{f.shap_value})
                    </span>
                  ))}
                </div>
              </div>
              <div className="shrink-0 flex items-center gap-4">
                <div className="text-right">
                  <p className="text-[11px] text-slate-400">Failure Prob ({p.prediction_horizon_days}d)</p>
                  <p className="text-lg font-bold text-white">{(p.failure_probability * 100).toFixed(1)}%</p>
                </div>
                <Link
                  to={`/drives/${encodeURIComponent(p.serial_number)}`}
                  className="px-3 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
                >
                  Profile
                </Link>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
