import React, { useEffect, useState } from 'react';
import { Settings } from 'lucide-react';
import { apiRequest } from '../api/client';
import { ErrorBanner, LoadingState } from '../components/StateViews';

export const SettingsPage: React.FC = () => {
  const [mediumMin, setMediumMin] = useState(35);
  const [highMin, setHighMin] = useState(70);
  const [horizonDays, setHorizonDays] = useState(14);
  const [autoAlerts, setAutoAlerts] = useState(true);
  const [deduplicate, setDeduplicate] = useState(true);
  const [loading, setLoading] = useState(true);
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    apiRequest<any>('/settings')
      .then((res) => {
        const rt = res.risk_thresholds || {};
        const ap = res.alert_policy || {};
        setMediumMin(rt.medium_min ?? 35);
        setHighMin(rt.high_min ?? 70);
        setHorizonDays(rt.prediction_horizon_days ?? 14);
        setAutoAlerts(ap.auto_generate_on_high_risk ?? true);
        setDeduplicate(ap.deduplicate_unchanged ?? true);
      })
      .catch((err) => setError(err.message || 'Failed to load settings.'))
      .finally(() => setLoading(false));
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setError('');
    try {
      await apiRequest('/settings/risk-thresholds', {
        method: 'PUT',
        body: JSON.stringify({
          medium_min: mediumMin,
          high_min: highMin,
          prediction_horizon_days: horizonDays,
        }),
      });
      await apiRequest('/settings/alert-policy', {
        method: 'PUT',
        body: JSON.stringify({
          auto_generate_on_high_risk: autoAlerts,
          deduplicate_unchanged: deduplicate,
        }),
      });
      setMsg('Risk thresholds and alert policies saved.');
    } catch (err: any) {
      setError(err.message || 'Failed to save settings.');
    }
  };

  if (loading) return <LoadingState message="Loading system configuration..." />;

  return (
    <div className="space-y-6 max-w-3xl">
      <div>
        <h1 className="text-2xl font-bold text-white">System Settings</h1>
        <p className="text-sm text-slate-400 mt-0.5">
          Configure operational risk classification thresholds, prediction horizon, and alert policies.
        </p>
      </div>

      {error && <ErrorBanner message={error} />}
      {msg && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-sm">
          {msg}
        </div>
      )}

      <form onSubmit={handleSave} className="bg-[#111827] border border-slate-800 rounded-xl p-6 space-y-5">
        <div className="flex items-center gap-2 text-sm font-semibold text-slate-200">
          <Settings className="w-4 h-4 text-cyan-400" />
          <span>Configurable Risk Thresholds (0–100 Score Scale)</span>
        </div>

        <p className="text-xs text-slate-400">
          These thresholds are configurable operational heuristics for triage (LOW &lt; Medium &lt; HIGH), not universal scientific constants.
        </p>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          <div>
            <label className="block text-xs text-slate-400 mb-1">Medium Risk Min Score</label>
            <input
              type="number"
              min={5}
              max={90}
              step={1}
              value={mediumMin}
              onChange={(e) => setMediumMin(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">High Risk Min Score</label>
            <input
              type="number"
              min={10}
              max={99}
              step={1}
              value={highMin}
              onChange={(e) => setHighMin(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-400 mb-1">Prediction Horizon (Days)</label>
            <input
              type="number"
              min={1}
              max={90}
              value={horizonDays}
              onChange={(e) => setHorizonDays(Number(e.target.value))}
              className="w-full px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>
        </div>

        <div className="space-y-2 pt-2 border-t border-slate-800 text-xs text-slate-300">
          <label className="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={autoAlerts} onChange={(e) => setAutoAlerts(e.target.checked)} />
            Automatically generate alerts when drives are classified as HIGH risk
          </label>
          <label className="flex items-center gap-2 cursor-pointer">
            <input type="checkbox" checked={deduplicate} onChange={(e) => setDeduplicate(e.target.checked)} />
            Deduplicate identical alerts for unchanged drive predictions
          </label>
        </div>

        <button type="submit" className="px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-xs font-semibold">
          Save Configuration
        </button>
      </form>
    </div>
  );
};
