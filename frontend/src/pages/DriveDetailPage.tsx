import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { ArrowLeft } from 'lucide-react';
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ChartEmpty, ChartLegend, ChartPanel, ChartTooltip, chartAxis, chartColors, chartDate, lineCursor, smartLabel } from '../components/Charts';
import { FeatureChart } from '../components/FeatureChart';
import { useScopedApi } from '../context/ResultScope';
import { RiskBadge } from '../components/RiskBadge';
import { ErrorBanner, LoadingState } from '../components/StateViews';



export const DriveDetailPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const { serial } = useParams<{ serial: string }>();
  const [detail, setDetail] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!serial) return;
    setLoading(true);
    scopedRequest(`/drives/${encodeURIComponent(serial)}`)
      .then(setDetail)
      .catch((err) => setError(err.message || 'Failed to load drive profile.'))
      .finally(() => setLoading(false));
  }, [serial]);

  if (loading) return <LoadingState message="Loading drive telemetry profile..." />;
  if (error) return <ErrorBanner message={error} />;
  if (!detail) return null;

  const { drive, latest_prediction, observations, recommendations, alerts, limitations_note } = detail;
  const shapData = latest_prediction?.top_contributing_features_json || [];
  const latestObs = observations.length > 0 ? observations[observations.length - 1] : null;

  const observationDate = latestObs?.observed_date ?? latest_prediction?.prediction_date;
  return (
    <div className="page drive-detail">
      <header className="page-header">
        <div className="min-w-0">
          <Link to="/monitoring" className="inline-flex items-center gap-2 text-sm font-semibold text-blue-700 hover:underline">
            <ArrowLeft className="size-4" aria-hidden="true" /> Drives
          </Link>
          <h1 className="mt-2 break-all">{drive.serial_number}</h1>
          <p>{drive.model} · {drive.capacity_bytes ? (drive.capacity_bytes / 1e12).toFixed(1) + ' TB' : 'Capacity unavailable'} · Datacenter {drive.datacenter || 'unavailable'}</p>
        </div>
        <RiskBadge category={drive.risk_category} score={drive.risk_score} />
      </header>

      <div className="split-wide">
        <FeatureChart title="Why this score?" description="Signed SHAP contributions for this observation. Positive values raise the model score."
          values={shapData} signed />
        <section className="surface p-5">
          <h2 className="font-bold">Risk assessment</h2>
          {observationDate && <p className="mt-1 text-xs text-slate-600">Latest observation {chartDate(observationDate)}</p>}
          {latest_prediction ? (
            <>
              <dl className="drive-score mt-3">
                <div><dt>Risk score</dt><dd>{latest_prediction.risk_score.toFixed(1)}<small>/100</small></dd></div>
                <div><dt>Model output</dt><dd>{(latest_prediction.failure_probability * 100).toFixed(1)}<small>%</small></dd></div>
                <div><dt>Horizon</dt><dd>{latest_prediction.prediction_horizon_days}<small> days</small></dd></div>
              </dl>
              <p className="mt-4 break-words text-sm leading-relaxed text-slate-700">{latest_prediction.explanation_text}</p>
            </>
          ) : <p className="mt-3 text-sm text-slate-600">This drive has no prediction for the selected model.</p>}
          {recommendations?.length > 0 && (
            <div className="mt-5 border-t border-slate-200 pt-4">
              <h3 className="text-sm font-bold">Recommended maintenance action</h3>
              <p className="mt-2 text-sm font-semibold">{recommendations[0].title}</p>
              <p className="mt-1 text-sm text-slate-700">{recommendations[0].action_summary}</p>
              <p className="mt-1 text-xs text-slate-600">{recommendations[0].rationale}</p>
            </div>
          )}
        </section>
      </div>

      <section aria-label="Historical SMART telemetry" className="split-equal">
        <ObservationChart title="Sector counts" description="Recorded reallocated and pending sectors." observations={observations}
          series={[{ key: 'smart_5_raw', name: 'Reallocated sectors', color: chartColors.blue }, { key: 'smart_197_raw', name: 'Pending sectors', color: chartColors.violet }]} count />
        <ObservationChart title="Drive temperature" description="Recorded temperature in degrees Celsius." observations={observations}
          series={[{ key: 'smart_194_raw', name: 'Temperature', color: chartColors.teal }]} />
      </section>

      {alerts?.length > 0 && (
        <section className="surface p-5" aria-label="Drive alerts">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="font-bold">Drive alerts</h2>
            <Link to="/alerts" className="button-secondary">Open alert queue</Link>
          </div>
          <ul className="mt-2 divide-y divide-slate-200">
            {alerts.map((alert: { id: number; status: string; generated_at: string; recommended_action: string }) => (
              <li key={alert.id} className="py-2 text-sm">
                <p className="capitalize font-semibold">{alert.status} · {new Date(alert.generated_at).toLocaleString()}</p>
                <p className="text-slate-600">{alert.recommended_action}</p>
              </li>
            ))}
          </ul>
        </section>
      )}

      {latestObs && (
        <section className="surface p-5">
          <h2 className="font-bold">Latest recorded SMART attributes</h2>
          <p className="mt-1 text-sm text-slate-600">{latestObs.observed_date}</p>
          <dl className="mt-4 grid grid-cols-1 gap-x-5 sm:grid-cols-2 xl:grid-cols-3">
            {Object.entries(latestObs.smart_attributes_json || {}).map(([key, value]) => (
              <div key={key} className="flex items-baseline justify-between gap-2 border-t border-slate-200 py-2">
                <dt className="text-xs font-medium" title={key}>{smartLabel(key)}</dt>
                <dd className="text-xs font-semibold tabular-nums">{value == null ? 'Unavailable' : String(value)}</dd>
              </div>
            ))}
          </dl>
        </section>
      )}
      {limitations_note && <p className="notice">{limitations_note}</p>}
    </div>
  );
};

function ObservationChart({ title, description, observations, series, count = false }: {
  title: string; description: string; observations: Record<string, unknown>[];
  series: { key: string; name: string; color: string }[]; count?: boolean;
}) {
  const hasValues = observations.some(row => series.some(item => typeof row[item.key] === 'number'));
  return (
    <ChartPanel title={title} description={description}>
      {hasValues ? (
        <>
          {series.length > 1 && <ChartLegend items={series} />}
          <div className="chart-stage h-[230px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={observations} accessibilityLayer margin={{ top: 9, right: 15 }}>
                <CartesianGrid stroke={chartColors.grid} vertical={false} />
                <XAxis dataKey="observed_date" {...chartAxis} minTickGap={28} tickFormatter={chartDate} />
                <YAxis {...chartAxis} width={48} allowDecimals={!count} unit={count ? undefined : '°C'} />
                <Tooltip cursor={lineCursor} content={<ChartTooltip unit={count ? '' : ' °C'} />} />
                {series.map(item => (
                  <Line key={item.key} type={count ? 'stepAfter' : 'linear'} dataKey={item.key} name={item.name}
                    stroke={item.color} strokeWidth={2} dot={{ r: 2 }} connectNulls={false} isAnimationActive={false} />
                ))}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </>
      ) : <ChartEmpty>No readings recorded for this attribute.</ChartEmpty>}
    </ChartPanel>
  );
}
