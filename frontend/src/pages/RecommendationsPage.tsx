import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useScopedApi } from '../context/ResultScope';
import { apiRequest } from '../api/client';
import { RecommendationItem } from '../types';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

const PRIORITY_STYLES: Record<string, string> = {
  critical: 'bg-rose-500/15 text-rose-800 border-rose-500/30',
  high: 'bg-rose-500/15 text-rose-800 border-rose-500/30',
  moderate: 'bg-amber-500/15 text-amber-900 border-amber-500/30',
  routine: 'bg-emerald-500/15 text-emerald-800 border-emerald-500/30',
};

export const RecommendationsPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const [items, setItems] = useState<RecommendationItem[]>([]);
  const [priority, setPriority] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadRecs = async () => {
    setLoading(true);
    try {
      const q = priority ? `?priority=${priority}` : '';
      const data = await scopedRequest<RecommendationItem[]>(`/recommendations${q}`);
      setItems(data);
      setError('');
    } catch (err: any) {
      setError(err.message || 'Failed to load maintenance recommendations.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRecs();
  }, [priority]);

  const updateStatus = async (id: number, status: 'in_progress' | 'completed' | 'dismissed') => {
    try {
      await apiRequest(`/recommendations/${id}`, {
        method: 'PATCH',
        body: JSON.stringify({ status }),
      });
      await loadRecs();
    } catch (err: any) {
      setError(err.message || 'Failed to update recommendation.');
    }
  };

  return (
    <div className="page maintenance-page">
      <div className="page-header">
        <div>
          <h1>Maintenance</h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Recommended actions for the selected dataset and model.
          </p>
        </div>

        <div className="filter-group" role="group" aria-label="Recommendation priority">
          {['', 'critical', 'moderate', 'routine'].map((p) => (
            <button
              key={p || 'all'}
              onClick={() => setPriority(p)}
              className="filter-button capitalize" aria-pressed={priority === p}
            >
              {p || 'All Priorities'}
            </button>
          ))}
        </div>
      </div>

      {error && <ErrorBanner message={error} />}

      {loading ? (
        <LoadingState message="Loading recommendations..." />
      ) : items.length === 0 ? (
        <EmptyState
          title="No Maintenance Recommendations"
          description="Run predictions on a preprocessed dataset to generate drive-specific maintenance recommendations."
        />
      ) : (
        <section className="surface record-list" aria-label="Recommendations">
          {items.map((r) => (
            <div key={r.id} className="record-row maintenance-row">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div className="flex items-center gap-3 flex-wrap">
                  <h3 className="text-sm font-semibold text-slate-900">{r.title}</h3>
                  <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase border ${PRIORITY_STYLES[r.priority] || ''}`}>
                    {r.priority}
                  </span>
                  <span className="text-xs text-slate-600 uppercase">{r.status.replace('_', ' ')}</span>
                </div>

                <div className="flex items-center gap-2">
                  {r.serial_number && (
                    <Link
                      to={`/drives/${encodeURIComponent(r.serial_number)}`}
                      className="button-secondary"
                    >
                      Inspect Drive
                    </Link>
                  )}
                  {r.status !== 'completed' && (
                    <button
                      onClick={() => updateStatus(r.id, 'completed')}
                      className="button-primary"
                    >
                      Complete
                    </button>
                  )}
                </div>
              </div>

              <p className="mt-2 text-sm text-slate-800">{r.action_summary}</p>
              <details className="prediction-explanation"><summary>Recommendation rationale</summary><p className="mt-2 text-xs text-slate-600">{r.rationale}</p></details>
            </div>
          ))}
        </section>
      )}
    </div>
  );
};
