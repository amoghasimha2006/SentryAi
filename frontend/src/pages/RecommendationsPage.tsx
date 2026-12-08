import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Wrench } from 'lucide-react';
import { apiRequest } from '../api/client';
import { RecommendationItem } from '../types';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

const PRIORITY_STYLES: Record<string, string> = {
  critical: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  high: 'bg-rose-500/15 text-rose-400 border-rose-500/30',
  moderate: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
  routine: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30',
};

export const RecommendationsPage: React.FC = () => {
  const [items, setItems] = useState<RecommendationItem[]>([]);
  const [priority, setPriority] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadRecs = async () => {
    setLoading(true);
    try {
      const q = priority ? `?priority=${priority}` : '';
      const data = await apiRequest<RecommendationItem[]>(`/recommendations${q}`);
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
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Maintenance Recommendations</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Actionable maintenance guidance grounded in observed SMART counters and model SHAP drivers.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {['', 'critical', 'moderate', 'routine'].map((p) => (
            <button
              key={p || 'all'}
              onClick={() => setPriority(p)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border capitalize ${
                priority === p
                  ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-300'
                  : 'bg-[#111827] border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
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
        <div className="space-y-3">
          {items.map((r) => (
            <div key={r.id} className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-3">
              <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div className="flex items-center gap-3 flex-wrap">
                  <Wrench className="w-4 h-4 text-cyan-400" />
                  <h3 className="text-sm font-semibold text-white">{r.title}</h3>
                  <span className={`px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase border ${PRIORITY_STYLES[r.priority] || ''}`}>
                    {r.priority}
                  </span>
                  <span className="text-xs text-slate-400 uppercase">{r.status.replace('_', ' ')}</span>
                </div>

                <div className="flex items-center gap-2">
                  {r.serial_number && (
                    <Link
                      to={`/drives/${encodeURIComponent(r.serial_number)}`}
                      className="px-2.5 py-1 rounded bg-slate-800 hover:bg-slate-700 text-xs text-cyan-300"
                    >
                      Inspect Drive
                    </Link>
                  )}
                  {r.status !== 'completed' && (
                    <button
                      onClick={() => updateStatus(r.id, 'completed')}
                      className="px-2.5 py-1 rounded bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-xs text-emerald-300"
                    >
                      Complete
                    </button>
                  )}
                </div>
              </div>

              <p className="text-xs text-slate-200">{r.action_summary}</p>
              <p className="text-xs text-slate-400">{r.rationale}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
