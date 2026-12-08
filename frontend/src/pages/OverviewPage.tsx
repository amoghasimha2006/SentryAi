import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Cpu,
  Database,
  HardDrive,
  ShieldAlert,
  ShieldCheck,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Legend,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest } from '../api/client';
import { StatCard } from '../components/StatCard';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

const RISK_COLORS: Record<string, string> = {
  LOW: '#10b981',
  MEDIUM: '#f59e0b',
  HIGH: '#f43f5e',
};

export const OverviewPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    apiRequest('/dashboard/overview')
      .then(setData)
      .catch((err) => setError(err.message || 'Failed to load dashboard overview.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState message="Loading fleet risk overview..." />;
  if (error) return <ErrorBanner message={error} />;

  const kpis = data?.kpis || {};
  const activeModel = data?.active_model;
  const charts = data?.charts || {};
  const comparison = data?.model_comparison;

  const hasData = kpis.total_unique_drives > 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Predictive Maintenance Overview</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            {data?.telemetry_notice}
          </p>
        </div>
        <div className="flex items-center gap-2 text-xs bg-[#111827] border border-slate-800 px-3 py-2 rounded-lg">
          <Cpu className="w-4 h-4 text-cyan-400" />
          <span className="text-slate-400">Training Status:</span>
          <span className="font-semibold text-slate-100 uppercase">{kpis.model_training_status}</span>
        </div>
      </div>

      {/* KPI Grid */}
      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <StatCard
          title="HDD Records Analyzed"
          value={kpis.total_records_analyzed?.toLocaleString() ?? 0}
          subtitle={kpis.latest_processing_date ? `Last processed: ${new Date(kpis.latest_processing_date).toLocaleDateString()}` : 'No dataset processed yet'}
          icon={Database}
          accent="blue"
        />
        <StatCard
          title="Unique Drives"
          value={kpis.total_unique_drives?.toLocaleString() ?? 0}
          subtitle={`${kpis.active_alerts ?? 0} active high-risk alerts`}
          icon={HardDrive}
          accent="cyan"
        />
        <StatCard
          title="High-Risk Drives"
          value={kpis.high_risk_drives ?? 0}
          subtitle={`${kpis.medium_risk_drives ?? 0} medium / ${kpis.low_risk_drives ?? 0} low risk`}
          icon={ShieldAlert}
          accent="rose"
        />
        <StatCard
          title="Active Model PR-AUC"
          value={activeModel ? `${(activeModel.metrics.pr_auc * 100).toFixed(1)}%` : 'N/A'}
          subtitle={activeModel ? `${activeModel.algorithm.toUpperCase()} • Acc ${(activeModel.metrics.accuracy * 100).toFixed(1)}%` : 'Train a model first'}
          icon={Activity}
          accent="emerald"
        />
      </div>

      {!hasData ? (
        <EmptyState
          title="No Backblaze HDD Datasets Analyzed Yet"
          description="Upload a Backblaze SMART CSV dataset (or load the built-in Backblaze-schema sample dataset) and run preprocessing + model training to populate live fleet analytics."
          action={
            <Link
              to="/datasets"
              className="inline-flex items-center gap-2 px-4 py-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 text-white text-sm font-semibold"
            >
              <Database className="w-4 h-4" />
              Go to Dataset Management
            </Link>
          }
        />
      ) : (
        <>
          {/* Secondary Risk Summary Strip */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-[#111827] border border-emerald-500/20 rounded-xl p-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <ShieldCheck className="w-6 h-6 text-emerald-400" />
                <div>
                  <p className="text-xs text-slate-400">Low Risk Drives</p>
                  <p className="text-xl font-bold text-emerald-400">{kpis.low_risk_drives}</p>
                </div>
              </div>
              <span className="text-xs text-slate-400">Routine monitoring</span>
            </div>
            <div className="bg-[#111827] border border-amber-500/20 rounded-xl p-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <AlertTriangle className="w-6 h-6 text-amber-400" />
                <div>
                  <p className="text-xs text-slate-400">Medium Risk Drives</p>
                  <p className="text-xl font-bold text-amber-400">{kpis.medium_risk_drives}</p>
                </div>
              </div>
              <span className="text-xs text-slate-400">Closer observation</span>
            </div>
            <div className="bg-[#111827] border border-rose-500/20 rounded-xl p-4 flex items-center justify-between">
              <div className="flex items-center gap-3">
                <CheckCircle2 className="w-6 h-6 text-rose-400" />
                <div>
                  <p className="text-xs text-slate-400">High Risk Drives</p>
                  <p className="text-xl font-bold text-rose-400">{kpis.high_risk_drives}</p>
                </div>
              </div>
              <span className="text-xs text-slate-400">Prioritize inspection</span>
            </div>
          </div>

          {/* Charts Row 1 */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-slate-200 mb-4">HDD Risk Distribution</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={charts.risk_distribution || []}
                      dataKey="value"
                      nameKey="name"
                      cx="50%"
                      cy="50%"
                      innerRadius={55}
                      outerRadius={85}
                      paddingAngle={3}
                    >
                      {(charts.risk_distribution || []).map((entry: any) => (
                        <Cell key={entry.key} fill={RISK_COLORS[entry.key] || '#38bdf8'} />
                      ))}
                    </Pie>
                    <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-slate-200 mb-4">Observed Failures Over Time</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <LineChart data={charts.failure_trends || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                    <XAxis dataKey="date" stroke="#94A3B8" tick={{ fontSize: 11 }} />
                    <YAxis stroke="#94A3B8" tick={{ fontSize: 11 }} />
                    <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                    <Line type="monotone" dataKey="failures" name="Observed Failures" stroke="#f43f5e" strokeWidth={2} dot={false} />
                  </LineChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          {/* Charts Row 2 */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-slate-200 mb-4">Drive Risk Distribution by Model</h2>
              <div className="h-64">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={charts.risk_by_model || []}>
                    <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                    <XAxis dataKey="model" stroke="#94A3B8" tick={{ fontSize: 10 }} />
                    <YAxis stroke="#94A3B8" tick={{ fontSize: 11 }} />
                    <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                    <Legend />
                    <Bar dataKey="LOW" stackId="a" fill="#10b981" />
                    <Bar dataKey="MEDIUM" stackId="a" fill="#f59e0b" />
                    <Bar dataKey="HIGH" stackId="a" fill="#f43f5e" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
              <h2 className="text-sm font-semibold text-slate-200 mb-4">
                Top SMART Attributes (Global SHAP Importance)
              </h2>
              {activeModel?.global_shap?.length ? (
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart
                      data={activeModel.global_shap.slice(0, 8)}
                      layout="vertical"
                      margin={{ left: 30 }}
                    >
                      <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                      <XAxis type="number" stroke="#94A3B8" tick={{ fontSize: 11 }} />
                      <YAxis dataKey="feature" type="category" stroke="#94A3B8" tick={{ fontSize: 11 }} width={120} />
                      <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                      <Bar dataKey="normalized_pct" name="SHAP Share (%)" fill="#06b6d4" radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : (
                <p className="text-sm text-slate-400 py-12 text-center">Train a model to view SHAP attribute importance.</p>
              )}
            </div>
          </div>

          {/* Model Comparison Banner */}
          {comparison && (
            <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
              <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2 mb-2">
                <h2 className="text-sm font-semibold text-slate-200">
                  Latest Model Comparison (LightGBM vs Random Forest)
                </h2>
                <Link to="/performance" className="text-xs text-cyan-400 hover:underline font-medium">
                  View ROC, PR Curves &amp; Confusion Matrix &rarr;
                </Link>
              </div>
              <p className="text-xs text-slate-400">{comparison.selection_rationale}</p>
            </div>
          )}
        </>
      )}
    </div>
  );
};
