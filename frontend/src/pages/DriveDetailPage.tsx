import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft, Info, ShieldAlert } from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest } from '../api/client';
import { RiskBadge } from '../components/RiskBadge';
import { ErrorBanner, LoadingState } from '../components/StateViews';

export const DriveDetailPage: React.FC = () => {
  const { serial } = useParams<{ serial: string }>();
  const [detail, setDetail] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!serial) return;
    setLoading(true);
    apiRequest(`/drives/${encodeURIComponent(serial)}`)
      .then(setDetail)
      .catch((err) => setError(err.message || 'Failed to load drive profile.'))
      .finally(() => setLoading(false));
  }, [serial]);

  if (loading) return <LoadingState message="Loading drive telemetry profile..." />;
  if (error) return <ErrorBanner message={error} />;
  if (!detail) return null;

  const { drive, latest_prediction, observations, recommendations, limitations_note } = detail;
  const shapData = latest_prediction?.top_contributing_features_json || [];
  const latestObs = observations.length > 0 ? observations[observations.length - 1] : null;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div className="flex items-center gap-3">
          <Link
            to="/monitoring"
            className="p-2 rounded-lg bg-[#111827] border border-slate-800 hover:border-slate-700 text-slate-300"
          >
            <ArrowLeft className="w-4 h-4" />
          </Link>
          <div>
            <h1 className="text-xl font-bold text-white font-mono">{drive.serial_number}</h1>
            <p className="text-xs text-slate-400">
              {drive.model} • {drive.capacity_bytes ? `${(drive.capacity_bytes / 1e12).toFixed(1)} TB` : 'Capacity N/A'} • Datacenter {drive.datacenter || 'N/A'}
            </p>
          </div>
        </div>
        <RiskBadge category={drive.risk_category} score={drive.risk_score} />
      </div>

      {/* Limitations Notice */}
      <div className="flex items-start gap-3 bg-cyan-500/10 border border-cyan-500/20 rounded-xl p-4 text-xs text-cyan-200">
        <Info className="w-4 h-4 text-cyan-400 shrink-0 mt-0.5" />
        <span>{limitations_note}</span>
      </div>

      {/* Prediction & SHAP Explanation */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
          <h2 className="text-sm font-semibold text-slate-200 flex items-center gap-2">
            <ShieldAlert className="w-4 h-4 text-cyan-400" />
            Failure Risk Assessment
          </h2>
          {latest_prediction ? (
            <>
              <div className="grid grid-cols-3 gap-3">
                <div className="bg-[#0B1120] p-3 rounded-lg border border-slate-800">
                  <p className="text-[11px] text-slate-400">Risk Score</p>
                  <p className="text-xl font-bold text-white">{latest_prediction.risk_score.toFixed(1)}/100</p>
                </div>
                <div className="bg-[#0B1120] p-3 rounded-lg border border-slate-800">
                  <p className="text-[11px] text-slate-400">Probability</p>
                  <p className="text-xl font-bold text-cyan-400">{(latest_prediction.failure_probability * 100).toFixed(1)}%</p>
                </div>
                <div className="bg-[#0B1120] p-3 rounded-lg border border-slate-800">
                  <p className="text-[11px] text-slate-400">Horizon</p>
                  <p className="text-xl font-bold text-slate-200">{latest_prediction.prediction_horizon_days}d</p>
                </div>
              </div>
              <p className="text-sm text-slate-300 leading-relaxed">{latest_prediction.explanation_text}</p>
            </>
          ) : (
            <p className="text-sm text-slate-400">No prediction generated yet for this drive.</p>
          )}

          {recommendations?.length > 0 && (
            <div className="pt-3 border-t border-slate-800">
              <p className="text-xs font-semibold uppercase text-slate-400 mb-2">Recommended Maintenance Action</p>
              <div className="bg-[#0B1120] border border-slate-800 rounded-lg p-3 space-y-1">
                <p className="text-sm font-semibold text-slate-100">{recommendations[0].title}</p>
                <p className="text-xs text-slate-300">{recommendations[0].action_summary}</p>
                <p className="text-xs text-slate-400 mt-1">{recommendations[0].rationale}</p>
              </div>
            </div>
          )}
        </div>

        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">
            SHAP Feature Contributions (Why this score?)
          </h2>
          {shapData.length > 0 ? (
            <div className="h-64">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={shapData} layout="vertical" margin={{ left: 35 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                  <XAxis type="number" stroke="#94A3B8" tick={{ fontSize: 11 }} />
                  <YAxis dataKey="feature" type="category" stroke="#94A3B8" tick={{ fontSize: 11 }} width={130} />
                  <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                  <Bar dataKey="shap_value" name="SHAP Impact">
                    {shapData.map((entry: any, i: number) => (
                      <Cell key={i} fill={entry.shap_value >= 0 ? '#f43f5e' : '#10b981'} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <p className="text-sm text-slate-400 py-12 text-center">No SHAP contributions available.</p>
          )}
        </div>
      </div>

      {/* Historical SMART Trend */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <h2 className="text-sm font-semibold text-slate-200 mb-4">Historical SMART Error &amp; Temperature Trajectory</h2>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={observations}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
              <XAxis dataKey="observed_date" stroke="#94A3B8" tick={{ fontSize: 11 }} />
              <YAxis stroke="#94A3B8" tick={{ fontSize: 11 }} />
              <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
              <Line type="monotone" dataKey="smart_5_raw" name="SMART 5 (Reallocated)" stroke="#f43f5e" strokeWidth={2} dot={false} />
              <Line type="monotone" dataKey="smart_197_raw" name="SMART 197 (Pending)" stroke="#f59e0b" strokeWidth={2} dot={false} />
              <Line type="monotone" dataKey="smart_194_raw" name="SMART 194 (Temp C)" stroke="#06b6d4" strokeWidth={2} dot={false} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      </div>

      {/* Latest SMART Attributes Table */}
      {latestObs && (
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-3">
            Latest Recorded SMART Attributes ({latestObs.observed_date})
          </h2>
          <div className="grid grid-cols-2 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6 gap-3">
            {Object.entries(latestObs.smart_attributes_json || {}).map(([k, v]) => (
              <div key={k} className="bg-[#0B1120] border border-slate-800 rounded-lg p-2.5">
                <p className="text-[11px] text-slate-400 truncate">{k}</p>
                <p className="text-sm font-semibold text-slate-100 font-mono">{String(v)}</p>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
};
