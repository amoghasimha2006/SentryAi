import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Bell, CheckCircle2, ShieldAlert } from 'lucide-react';
import { apiRequest } from '../api/client';
import { AlertItem } from '../types';
import { RiskBadge } from '../components/RiskBadge';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

export const AlertsPage: React.FC = () => {
  const [alerts, setAlerts] = useState<AlertItem[]>([]);
  const [statusFilter, setStatusFilter] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  const loadAlerts = async () => {
    setLoading(true);
    try {
      const q = statusFilter ? `?status_filter=${statusFilter}` : '';
      const data = await apiRequest<AlertItem[]>(`/alerts${q}`);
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
    try {
      await apiRequest(`/alerts/${alertId}`, {
        method: 'PATCH',
        body: JSON.stringify({
          status,
          resolution_note: status === 'resolved' ? 'Reviewed and handled by operator' : undefined,
        }),
      });
      await loadAlerts();
    } catch (err: any) {
      setError(err.message || 'Failed to update alert.');
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Alerts &amp; Notifications</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Deduplicated system-generated alerts for drives classified as High Risk.
          </p>
        </div>

        <div className="flex items-center gap-2">
          {['', 'active', 'acknowledged', 'resolved'].map((st) => (
            <button
              key={st || 'all'}
              onClick={() => setStatusFilter(st)}
              className={`px-3 py-1.5 rounded-lg text-xs font-medium border capitalize ${
                statusFilter === st
                  ? 'bg-cyan-500/20 border-cyan-500/40 text-cyan-300'
                  : 'bg-[#111827] border-slate-800 text-slate-400 hover:text-slate-200'
              }`}
            >
              {st || 'All'}
            </button>
          ))}
        </div>
      </div>

      {error && <ErrorBanner message={error} />}

      {loading ? (
        <LoadingState message="Loading system alerts..." />
      ) : alerts.length === 0 ? (
        <EmptyState
          title="No Alerts Found"
          description="No high-risk alerts match the selected filter. System alerts are automatically generated when predictions classify drives as HIGH risk."
        />
      ) : (
        <div className="space-y-3">
          {alerts.map((a) => (
            <div
              key={a.id}
              className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4"
            >
              <div className="space-y-2">
                <div className="flex items-center gap-3 flex-wrap">
                  {a.status === 'resolved' ? (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                  ) : (
                    <ShieldAlert className="w-4 h-4 text-rose-400" />
                  )}
                  <Link
                    to={`/drives/${encodeURIComponent(a.serial_number)}`}
                    className="font-mono text-sm font-bold text-cyan-300 hover:underline"
                  >
                    {a.serial_number}
                  </Link>
                  <RiskBadge category={a.risk_category} score={a.risk_score} />
                  <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300 text-[11px] uppercase font-semibold">
                    {a.status}
                  </span>
                  {a.is_demo && (
                    <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[11px]">Demo Notice</span>
                  )}
                </div>
                <p className="text-xs text-slate-300">{a.recommended_action}</p>
                <p className="text-[11px] text-slate-500">
                  Generated: {new Date(a.generated_at).toLocaleString()}
                  {a.resolved_at ? ` • Resolved: ${new Date(a.resolved_at).toLocaleString()}` : ''}
                </p>
              </div>

              <div className="flex items-center gap-2 shrink-0">
                {a.status === 'active' && (
                  <button
                    onClick={() => handleUpdateStatus(a.id, 'acknowledged')}
                    className="px-3 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs font-medium"
                  >
                    Acknowledge
                  </button>
                )}
                {a.status !== 'resolved' ? (
                  <button
                    onClick={() => handleUpdateStatus(a.id, 'resolved')}
                    className="px-3 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-xs font-medium"
                  >
                    Mark Resolved
                  </button>
                ) : (
                  <button
                    onClick={() => handleUpdateStatus(a.id, 'active')}
                    className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs"
                  >
                    Reopen
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
