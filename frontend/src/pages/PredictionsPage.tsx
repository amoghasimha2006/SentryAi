import { smartLabel } from '../components/Charts';
import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Play, RefreshCw } from 'lucide-react';
import { apiRequest } from '../api/client';
import { useResultScope, useScopedApi } from '../context/ResultScope';
import { RiskBadge } from '../components/RiskBadge';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

export const PredictionsPage: React.FC = () => {
  const [predictions, setPredictions] = useState<any[]>([]);
  const { dataset, modelId } = useResultScope();
  const scopedRequest = useScopedApi();
  const [riskFilter, setRiskFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');

  const loadData = async () => {
    setLoading(true);
    try {
      const results = await scopedRequest<any[]>(`/predictions${riskFilter ? `?risk_category=${riskFilter}` : ''}`);
      setPredictions(results);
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
    if (!dataset || !modelId) return;
    setRunning(true);
    setError('');
    setMessage('');
    try {
      const res = await apiRequest<any>(`/predictions/run/${dataset.id}?model_version_id=${modelId}`, { method: 'POST' });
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
    <div className="page predictions-page">
      <div className="page-header">
        <div>
          <h1>Drive predictions</h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Model-derived drive risk scores (0–100) and SHAP explanations for historical observations.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            disabled={!modelId || running}
            onClick={handleRunPredictions}
            className="button-primary"
          >
            {running ? <RefreshCw className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            <span>{running ? 'Scoring...' : 'Score selected model'}</span>
          </button>
        </div>
      </div>

      {error && <ErrorBanner message={error} />}
      {message && (
        <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 text-sm">
          {message}
        </div>
      )}

      <div className="filter-group" role="group" aria-label="Prediction risk">
        {['', 'HIGH', 'MEDIUM', 'LOW'].map((cat) => (
          <button
            key={cat || 'ALL'}
            onClick={() => setRiskFilter(cat)}
            className="filter-button capitalize" aria-pressed={riskFilter === cat}
          >
            {cat ? cat.toLowerCase() : 'All risks'}
          </button>
        ))}
      </div>

      {loading ? (
        <LoadingState message="Loading drive predictions..." />
      ) : predictions.length === 0 ? (
        <EmptyState
          title="No Predictions Available"
          description="Preprocess a dataset, train a model, and run predictions to view drive-level model scores."
        />
      ) : (
        <section className="surface record-list" aria-label="Scored drives">
          {predictions.map(p => (
            <article key={p.id} className="record-row prediction-row">
              <div className="prediction-head">
                <Link to={'/drives/' + encodeURIComponent(p.serial_number)} className="break-all font-mono text-sm font-bold text-blue-800 hover:underline">{p.serial_number}</Link>
                <span className="break-words text-xs text-slate-600">{p.model}</span>
                <RiskBadge category={p.risk_category} />
                <div><strong className="tabular-nums">{p.risk_score.toFixed(1)} / 100</strong><p className="text-xs text-slate-600">{p.prediction_horizon_days}-day score</p></div>
              </div>
              <details className="prediction-explanation">
                <summary>Score explanation</summary>
                <p className="mt-2 text-xs text-slate-700">{p.explanation_text}</p>
                <dl className="mt-2 divide-y divide-slate-200">
                  {(p.top_contributing_features || []).slice(0,4).map((f: any) => (
                    <div key={f.feature} className="flex flex-wrap justify-between gap-2 py-1.5 text-xs">
                      <dt title={f.feature}>{smartLabel(f.feature)}</dt>
                      <dd className="tabular-nums">Observed {f.observed_value ?? '—'} · SHAP {f.shap_value >= 0 ? '+' : ''}{f.shap_value}</dd>
                    </div>
                  ))}
                </dl>
                <Link to={'/drives/' + encodeURIComponent(p.serial_number)} className="mt-2 inline-block text-xs font-semibold text-blue-700 hover:underline">Inspect drive and full explanation</Link>
              </details>
            </article>
          ))}
        </section>
      )}
    </div>
  );
};
