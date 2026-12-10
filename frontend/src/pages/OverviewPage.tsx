import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpRight } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { useScopedApi } from '../context/ResultScope';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import { ChartEmpty, ChartLegend, ChartPanel, ChartTooltip, chartAxis, chartColors, chartDate, shortLabel } from '../components/Charts';
import { FeatureChart } from '../components/FeatureChart';
import { averagePrecision, type AveragePrecisionMetrics } from '../modelMetrics';

const RISK_COLORS: Record<string, string> = { LOW: chartColors.low, MEDIUM: chartColors.medium, HIGH: chartColors.high };

function Kpi({ title, value, note }: { title: string; value: string | number; note: string }) {
  return <div className="kpi"><dt>{title}</dt><dd>{value}</dd><small>{note}</small></div>;
}



interface OverviewData {
  kpis: {
    total_records_analyzed: number;
    total_unique_drives: number;
    high_risk_drives: number;
    medium_risk_drives: number;
    low_risk_drives: number;
    active_alerts: number;
    latest_processing_date: string | null;
    model_training_status: string;
  };
  active_model: {
    algorithm: string;
    metrics?: (AveragePrecisionMetrics & { accuracy?: number }) | null;
    global_shap?: { feature: string; normalized_pct: number }[];
  } | null;
  charts: {
    risk_distribution: { name: string; key: string; value: number }[];
    failure_trends: { date: string; failures: number }[];
    risk_by_model: { model: string; LOW: number; MEDIUM: number; HIGH: number }[];
  };
  model_comparison: { selection_rationale?: string } | null;
}

function percentage(value?: number | null, digits = 1) {
  return typeof value === 'number' && Number.isFinite(value) ? `${(value * 100).toFixed(digits)}%` : 'Unavailable';
}

export const OverviewPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    scopedRequest<OverviewData>('/dashboard/overview')
      .then(setData)
      .catch((err) => setError(err.message || 'Failed to load dashboard overview.'))
      .finally(() => setLoading(false));
  }, []);

  if (loading) return <LoadingState message="Loading fleet risk overview..." />;
  if (error) return <ErrorBanner message={error} />;
  if (!data) return <ErrorBanner message="The dashboard returned no data." />;

  const { kpis, active_model: activeModel, charts, model_comparison: comparison } = data;

  const hasData = kpis.total_unique_drives > 0;
  const hasPredictions = charts.risk_distribution.some(entry => entry.value > 0);

  const riskTotal = charts.risk_distribution.reduce((total, entry) => total + entry.value, 0);
  const riskColor = (key: string) => RISK_COLORS[key] ?? chartColors.blue;

  return (
    <div className="page overview-page">
      <header className="overview-heading">
        <div>
          <h1>Fleet overview</h1>
          <p>Historical drive health, predicted risk, and maintenance alerts.</p>
        </div>
        {hasData && <Link to="/monitoring" className="button-primary">View drives <ArrowUpRight className="size-4" aria-hidden="true" /></Link>}
      </header>

      <dl className="overview-kpis">
        <Kpi title="Records analyzed" value={kpis.total_records_analyzed?.toLocaleString() ?? 0}
          note={kpis.latest_processing_date ? 'Processed ' + new Date(kpis.latest_processing_date).toLocaleDateString() : 'No dataset processed yet'} />
        <Kpi title="Unique drives" value={kpis.total_unique_drives?.toLocaleString() ?? 0} note={kpis.active_alerts + ' active alerts'} />
        <Kpi title="High-risk drives" value={hasPredictions ? kpis.high_risk_drives : '—'} note={hasPredictions ? kpis.medium_risk_drives + ' medium · ' + kpis.low_risk_drives + ' low' : 'No predictions yet'} />
        <Kpi title="Model average precision" value={percentage(averagePrecision(activeModel?.metrics), 2)}
          note={activeModel ? activeModel.algorithm.replace(/_/g, ' ') + ' · ' + percentage(activeModel.metrics?.accuracy) + ' accuracy' : kpis.model_training_status.replace(/_/g, ' ')} />
      </dl>

      {!hasData ? (
        <EmptyState title="Start with sample data" description="Load or upload a dataset, preprocess it, and train a model to populate this view."
          action={<Link to="/datasets" className="button-primary">Open datasets</Link>} />
      ) : (
        <>
          <div className="split-wide">
            <ChartPanel title="Observed failures over time" description="Daily recorded failures in the selected historical dataset.">
              {charts.failure_trends?.length ? (
                <div className="chart-stage h-[225px]">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={charts.failure_trends} accessibilityLayer margin={{ top: 8, right: 7, bottom: 2, left: 0 }}>
                      <CartesianGrid stroke={chartColors.grid} vertical={false} />
                      <XAxis dataKey="date" {...chartAxis} tickFormatter={chartDate} minTickGap={27} />
                      <YAxis {...chartAxis} allowDecimals={false} width={34} />
                      <Tooltip cursor={false} content={<ChartTooltip />} />
                      <Bar name="Observed failures" dataKey="failures" maxBarSize={24} fill={chartColors.rose} radius={[4,4,0,0]} isAnimationActive={false} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              ) : <ChartEmpty>No historical failure observations for this dataset.</ChartEmpty>}
            </ChartPanel>

            <ChartPanel title="Predicted fleet risk" description="Risk groups for drives scored by the selected model.">
              {hasPredictions ? (
                <>
                  <div className="chart-stage h-[176px]">
                    <ResponsiveContainer width="100%" height="100%">
                      <PieChart>
                        <Pie data={charts.risk_distribution} dataKey="value" nameKey="name" innerRadius={53} outerRadius={74}
                          paddingAngle={2} isAnimationActive={false} stroke="none">
                          {charts.risk_distribution.map(entry => <Cell key={entry.key} fill={riskColor(entry.key)} />)}
                        </Pie>
                        <Tooltip content={<ChartTooltip />} />
                      </PieChart>
                    </ResponsiveContainer>
                    <div className="risk-total"><strong>{riskTotal.toLocaleString()}</strong>scored drives</div>
                  </div>
                  <dl className="divide-y divide-slate-200 text-xs">
                    {charts.risk_distribution.map(entry => (
                      <div className="flex items-center justify-between py-1.5" key={entry.key}>
                        <dt className="flex items-center gap-2"><span className="chart-swatch" style={{backgroundColor: riskColor(entry.key)}} />{entry.name}</dt>
                        <dd className="font-semibold tabular-nums">{entry.value.toLocaleString()}</dd>
                      </div>
                    ))}
                  </dl>
                </>
              ) : <ChartEmpty><Link to="/training" className="font-semibold text-blue-700 underline">Train a model to view risk predictions</Link></ChartEmpty>}
            </ChartPanel>
          </div>

          <div className="split-equal">
            <ChartPanel title="Risk by drive model" description="Counts of scored drives grouped by hardware model.">
              {charts.risk_by_model?.length ? (
                <>
                  <div className="chart-stage overflow-y-auto" style={{ maxHeight: 400 }}>
                    <div style={{ height: Math.max(190, charts.risk_by_model.length * 32 + 32) }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <BarChart data={charts.risk_by_model} layout="vertical" accessibilityLayer margin={{ right: 12 }}>
                          <CartesianGrid stroke={chartColors.grid} horizontal={false} />
                          <XAxis type="number" {...chartAxis} allowDecimals={false} />
                          <YAxis dataKey="model" type="category" {...chartAxis} tickFormatter={v => shortLabel(v, 18)} width={118} interval={0} />
                          <Tooltip cursor={false} content={<ChartTooltip />} />
                          {Object.entries(RISK_COLORS).map(([key, color]) => <Bar key={key} dataKey={key} name={key[0] + key.slice(1).toLowerCase()} stackId="risk" fill={color} maxBarSize={17} isAnimationActive={false} />)}
                        </BarChart>
                      </ResponsiveContainer>
                    </div>
                  </div>
                  <ChartLegend items={[{ name: 'Low', color: chartColors.low }, { name: 'Medium', color: chartColors.medium }, { name: 'High', color: chartColors.high }]} />
                  <details className="mt-3 text-xs">
                    <summary className="cursor-pointer font-semibold text-blue-700">Read risk counts by drive model</summary>
                    <table className="mt-2 w-full text-left">
                      <thead><tr><th scope="col">Model</th><th scope="col">Low</th><th scope="col">Medium</th><th scope="col">High</th></tr></thead>
                      <tbody>{charts.risk_by_model.map(entry => (
                        <tr key={entry.model} className="border-t border-slate-200">
                          <th scope="row" className="break-all py-1.5 pr-2">{entry.model}</th><td>{entry.LOW}</td><td>{entry.MEDIUM}</td><td>{entry.HIGH}</td>
                        </tr>
                      ))}</tbody>
                    </table>
                  </details>
                </>
              ) : <ChartEmpty>No drive-model risk data for this selection.</ChartEmpty>}
            </ChartPanel>
            <FeatureChart title="Top contributors across drives" description="Global SHAP importance for the selected model." values={activeModel?.global_shap?.slice(0, 8) ?? []} />
          </div>

          {comparison && <section className="surface flex flex-wrap items-center justify-between gap-3 p-5">
            <div><h2 className="font-semibold">Model comparison</h2><p className="mt-1 text-sm text-slate-600">{comparison.selection_rationale}</p></div>
            <Link to="/performance" className="button-secondary">Open evaluation <ArrowUpRight className="size-4" aria-hidden="true" /></Link>
          </section>}
        </>
      )}
    </div>
  );
};
