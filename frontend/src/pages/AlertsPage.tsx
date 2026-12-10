import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { useScopedApi } from '../context/ResultScope';
import { apiRequest } from '../api/client';
import { AlertItem } from '../types';
import { RiskBadge } from '../components/RiskBadge';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

export const AlertsPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [resolving, setResolving] = useState<number | null>(null);
  const [note, setNote] = useState('');
  const [updating, setUpdating] = useState<number | null>(null);

  const loadAlerts = async () => {
    setLoading(true);
    try {
      const q = statusFilter ? `?status_filter=${statusFilter}` : '';
      const data = await scopedRequest<AlertItem[]>(`/alerts${q}`);
      setAlerts(data);
      setError('');
    } catch (err: any) {
      setError(err.message || 'Failed to load alerts.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAlerts();
  }, [statusFilter]);

  const handleUpdateStatus = async (alertId: number, status: 'acknowledged' | 'resolved' | 'active') => {
    setUpdating(alertId);
    try {
      await apiRequest(`/alerts/${alertId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          status,
          resolution_note: status === 'resolved' ? note.trim() || 'Reviewed and handled by operator' : undefined,
        }),
      });
      setResolving(null);
      await loadAlerts();
    } catch (err: any) {
      setError(err.message || 'Failed to update alert.');
    } finally {
      setUpdating(null);
    }
  };

  return (
    <div className="page alerts-page">
      <header className="page-header">
        <div>
          <h1>Alerts</h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Deduplicated system-generated alerts for drives classified as High Risk.
          </p>
        </div>

        <div className="filter-group" role="group" aria-label="Alert status">
          {['', 'active', 'acknowledged', 'resolved'].map((st) => (
            <button
              key={st || 'all'}
              onClick={() => setStatusFilter(st)}
              className="filter-button capitalize"
              aria-pressed={statusFilter === st}
            >
              {st || 'All'}
            </button>
          ))}
        </div>
      </header>

      {error && <ErrorBanner message={error} />}

      {loading ? (
        <LoadingState message="Loading system alerts..." />
      ) : alerts.length === 0 ? (
        <EmptyState
          title="No Alerts Found"
          description="No high-risk alerts match the selected filter. System alerts are automatically generated when predictions classify drives as HIGH risk."
        />
      ) : (
        <section className="surface record-list" aria-label="Alert queue">
          {alerts.map((a) => (
            <article key={a.id} className="record-row">
              <div className="record-summary">
              <div className="space-y-2">
                <div className="flex items-center gap-3 flex-wrap">
                  <Link
                    to={`/drives/${encodeURIComponent(a.serial_number)}`}
                    className="font-mono text-sm font-bold text-blue-800 hover:underline"
                  >
                    {a.serial_number}
                  </Link>
                  <RiskBadge category={a.risk_category} score={a.risk_score} />
                  <span className="text-xs capitalize font-semibold text-slate-600">
                    {a.status}
                  </span>
                  {a.is_demo && (
                    <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-900 text-[11px]">Demo Notice</span>
                  )}
                </div>
                <p className="text-xs text-slate-700">{a.recommended_action}</p>
                <p className="text-[11px] text-slate-600">
                  Generated: {new Date(a.generated_at).toLocaleString()}
                  {a.resolved_at ? ` • Resolved: ${new Date(a.resolved_at).toLocaleString()}` : ''}
                </p>
                {a.resolution_note && <p className="alert-note"><strong>Resolution note</strong> {a.resolution_note}</p>}
              </div>

              <div className="flex flex-wrap items-center gap-2">
                {a.status === 'active' && (
                  <button
                    onClick={() => handleUpdateStatus(a.id, 'acknowledged')}
                    className="button-secondary" disabled={updating !== null}
                  >
                    Acknowledge
                  </button>
                )}
                {a.status !== 'resolved' ? (
                  <button
                    onClick={() => { setResolving(a.id); setNote(a.resolution_note || ''); }}
                    className="button-primary" aria-expanded={resolving === a.id}
                  >
                    Mark Resolved
                  </button>
                ) : (
                  <button
                    onClick={() => handleUpdateStatus(a.id, 'active')}
                    className="button-secondary" disabled={updating !== null}
                  >
                    Reopen
                  </button>
                )}
              </div>
              </div>
              {resolving === a.id && <form className="alert-note mt-3" onSubmit={event => { event.preventDefault(); void handleUpdateStatus(a.id, 'resolved'); }}>
                <label htmlFor={`resolution-${a.id}`} className="mb-1 block font-semibold">Resolution note</label>
                <textarea id={`resolution-${a.id}`} className="control w-full" rows={2} maxLength={500} value={note} onChange={event => setNote(event.target.value)} />
                <div className="mt-2 flex flex-wrap gap-2">
                  <button type="submit" className="button-primary" disabled={updating !== null}>Resolve alert</button>
                  <button type="button" className="button-secondary" onClick={() => setResolving(null)}>Cancel</button>
                </div>
              </form>}
            </article>
          ))}
        </section>
      )}
    </div>
  );
};
