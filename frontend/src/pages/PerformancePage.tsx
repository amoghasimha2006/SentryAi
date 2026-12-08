import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest } from '../api/client';
import { ModelVersion } from '../types';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

export const PerformancePage: React.FC = () => {
  const [versions, setVersions] = useState<ModelVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    apiRequest<ModelVersion[]>('/models/versions')
      .then(setVersions)
      .catch((err) => setError(err.message || 'Failed to load model metrics.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState message="Loading model evaluation metrics..." />;
  if (error) return <ErrorBanner message={error} />;
  if (versions.length === 0) {
    return (
      <EmptyState
        title="No Trained Models Available"
        description="Train LightGBM and Random Forest in the Model Training Center to inspect ROC curves, PR curves, confusion matrices, and SHAP explanations."
      />
    );
  }

  const latestLgbm = versions.find((v) => v.algorithm === 'lightgbm') || versions[0];
  const latestRf = versions.find((v) => v.algorithm === 'random_forest');
  const active = versions.find((v) => v.is_active) || latestLgbm;

  const comparisonData = [
    {
      metric: 'Accuracy',
      LightGBM: Number(((latestLgbm?.metrics_json.accuracy || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.accuracy || 0) * 100).toFixed(1)),
    },
    {
      metric: 'Precision',
      LightGBM: Number(((latestLgbm?.metrics_json.precision || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.precision || 0) * 100).toFixed(1)),
    },
    {
      metric: 'Recall',
      LightGBM: Number(((latestLgbm?.metrics_json.recall || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.recall || 0) * 100).toFixed(1)),
    },
    {
      metric: 'F1-Score',
      LightGBM: Number(((latestLgbm?.metrics_json.f1_score || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.f1_score || 0) * 100).toFixed(1)),
    },
    {
      metric: 'ROC-AUC',
      LightGBM: Number(((latestLgbm?.metrics_json.roc_auc || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.roc_auc || 0) * 100).toFixed(1)),
    },
    {
      metric: 'PR-AUC',
      LightGBM: Number(((latestLgbm?.metrics_json.pr_auc || 0) * 100).toFixed(1)),
      RandomForest: Number(((latestRf?.metrics_json.pr_auc || 0) * 100).toFixed(1)),
    },
  ];

  const cm = active.metrics_json.confusion_matrix || { tn: 0, fp: 0, fn: 0, tp: 0 };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-white">Model Performance &amp; Explainability</h1>
        <p className="text-sm text-slate-400 mt-0.5">
          Active Model: <span className="text-cyan-300 font-semibold">{active.name}</span> • {active.validation_strategy}
        </p>
      </div>

      {/* Comparison & Confusion Matrix */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">LightGBM vs Random Forest (%)</h2>
          <div className="h-72">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="metric" stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 100]} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                <Legend />
                <Bar dataKey="LightGBM" fill="#06b6d4" radius={[4, 4, 0, 0]} />
                {latestRf && <Bar dataKey="RandomForest" fill="#6366f1" radius={[4, 4, 0, 0]} />}
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
          <h2 className="text-sm font-semibold text-slate-200">Confusion Matrix ({active.algorithm.toUpperCase()})</h2>
          <div className="grid grid-cols-2 gap-3 text-center">
            <div className="bg-emerald-500/10 border border-emerald-500/30 rounded-xl p-5">
              <p className="text-xs text-slate-400">True Negative (Healthy)</p>
              <p className="text-2xl font-bold text-emerald-400 mt-1">{cm.tn}</p>
            </div>
            <div className="bg-amber-500/10 border border-amber-500/30 rounded-xl p-5">
              <p className="text-xs text-slate-400">False Positive (False Alarm)</p>
              <p className="text-2xl font-bold text-amber-400 mt-1">{cm.fp}</p>
            </div>
            <div className="bg-rose-500/10 border border-rose-500/30 rounded-xl p-5">
              <p className="text-xs text-slate-400">False Negative (Missed Failure)</p>
              <p className="text-2xl font-bold text-rose-400 mt-1">{cm.fn}</p>
            </div>
            <div className="bg-cyan-500/10 border border-cyan-500/30 rounded-xl p-5">
              <p className="text-xs text-slate-400">True Positive (Caught Failure)</p>
              <p className="text-2xl font-bold text-cyan-300 mt-1">{cm.tp}</p>
            </div>
          </div>
          <p className="text-xs text-slate-400">
            False-Alarm Rate: <span className="text-slate-200 font-semibold">{((active.metrics_json.false_alarm_rate || 0) * 100).toFixed(2)}%</span>
          </p>
        </div>
      </div>

      {/* ROC & PR Curves */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">
            ROC Curve (AUC = {(active.metrics_json.roc_auc || 0).toFixed(4)})
          </h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={active.metrics_json.roc_curve || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="fpr" type="number" domain={[0, 1]} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 1]} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                <Line type="monotone" dataKey="tpr" name="TPR" stroke="#06b6d4" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h2 className="text-sm font-semibold text-slate-200 mb-4">
            Precision-Recall Curve (PR-AUC = {(active.metrics_json.pr_auc || 0).toFixed(4)})
          </h2>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={active.metrics_json.pr_curve || []}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                <XAxis dataKey="recall" type="number" domain={[0, 1]} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 1]} stroke="#94A3B8" tick={{ fontSize: 11 }} />
                <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                <Line type="monotone" dataKey="precision" name="Precision" stroke="#10b981" strokeWidth={2} dot={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      {/* Global SHAP Importance */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <h2 className="text-sm font-semibold text-slate-200 mb-4">Global SHAP Feature Importance</h2>
        <div className="h-72">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={(active.global_shap_json || []).slice(0, 10)} layout="vertical" margin={{ left: 40 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
              <XAxis type="number" stroke="#94A3B8" tick={{ fontSize: 11 }} />
              <YAxis dataKey="feature" type="category" stroke="#94A3B8" tick={{ fontSize: 11 }} width={140} />
              <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
              <Bar dataKey="normalized_pct" name="Global SHAP Share (%)" fill="#06b6d4" radius={[0, 4, 4, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>
    </div>
  );
};
