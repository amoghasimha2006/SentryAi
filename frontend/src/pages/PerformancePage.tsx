import React, { useEffect, useState } from 'react';
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ChartEmpty, ChartLegend, ChartPanel, ChartTooltip, chartAxis, chartColors, lineCursor } from '../components/Charts';
import { FeatureChart } from '../components/FeatureChart';
import { useResultScope, useScopedApi } from '../context/ResultScope';
import { ModelVersion } from '../types';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';
import { averagePrecision } from '../modelMetrics';



export const PerformancePage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const { modelId } = useResultScope();
  const [versions, setVersions] = useState<ModelVersion[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    scopedRequest<ModelVersion[]>('/models/versions')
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

  const latestLgbm = versions.find(model => model.algorithm === 'lightgbm');
  const latestRf = versions.find(model => model.algorithm === 'random_forest');
  const active = versions.find(model => model.id === modelId) ?? versions[0];
  const percent = (value?: number | null, digits = 1) => value == null ? null : Number((value * 100).toFixed(digits));
  const display = (value?: number | null) => value == null ? 'Unavailable' : `${percent(value)}%`;
  const labels = {
    accuracy: 'Accuracy',
    balanced_accuracy: 'Balanced accuracy',
    precision: 'Precision',
    recall: 'Recall',
    f1_score: 'F1',
    roc_auc: 'ROC-AUC',
    average_precision: 'Average precision',
    specificity: 'Specificity',
    false_alarm_rate: 'False positive rate',
  } as const;
  const comparisonData = (Object.keys(labels) as Array<keyof typeof labels>).map(metric => ({
    metric: labels[metric],
    LightGBM: metric === 'average_precision' ? percent(averagePrecision(latestLgbm?.metrics_json), 2) : percent(latestLgbm?.metrics_json[metric]),
    RandomForest: metric === 'average_precision' ? percent(averagePrecision(latestRf?.metrics_json), 2) : percent(latestRf?.metrics_json[metric]),
  }));
  const me = active.metrics_json;
  const cm = me.confusion_matrix;
  return (
    <div className="page performance-page">
      <header className="page-header">
        <div><h1>Model performance</h1><p>{active.name} · {active.validation_strategy}</p></div>
      </header>

      <dl className="evaluation-strip surface">
        <div><dt>Evaluation cohort</dt><dd>{me.evaluation_set === 'held_out_test' ? 'Held-out test' : 'Selection validation'}</dd></div>
        <div><dt>Observations</dt><dd>{me.validation_samples?.toLocaleString() ?? 'Unavailable'}</dd></div>
        <div><dt>Positive observations</dt><dd>{me.validation_positives?.toLocaleString() ?? 'Unavailable'}</dd></div>
        <div><dt>Drives</dt><dd>{me.evaluation_drives ?? me.validation_drives ?? 'Unavailable'}</dd></div>
        <div><dt>Majority-class accuracy</dt><dd>{display(me.majority_baseline_accuracy)}</dd></div>
        <div><dt>High-risk cutoff</dt><dd>{display(me.decision_threshold)}</dd></div>
      </dl>
      {(me.evaluation_set === 'selection_validation' || me.validation_warning || me.majority_baseline_accuracy == null) && (
        <div className="notice space-y-1">
          {me.evaluation_set === 'selection_validation' && <p>Model and cutoff selection used this cohort. An independent test estimate is unavailable.</p>}
          {me.validation_warning && <p>{me.validation_warning}</p>}
          {me.majority_baseline_accuracy == null && <p>This historical run predates corrected evaluation. Retrain for updated metrics.</p>}
        </div>
      )}

      <div className="split-wide">
        <ChartPanel title="Model comparison" description="Compare the same evaluation metrics for each trained model. Missing values are marked unavailable below.">
          <ChartLegend items={[
            ...(latestLgbm ? [{ name: 'LightGBM', color: chartColors.blue }] : []),
            ...(latestRf ? [{ name: 'Random Forest', color: chartColors.violet }] : []),
          ]} />
          <div className="chart-stage h-[335px]">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData} layout="vertical" accessibilityLayer margin={{ right: 16 }}>
                <CartesianGrid stroke={chartColors.grid} horizontal={false} />
                <XAxis type="number" domain={[0, 100]} unit="%" {...chartAxis} />
                <YAxis type="category" dataKey="metric" width={114} {...chartAxis} />
                <Tooltip cursor={false} content={<ChartTooltip unit="%" />} />
                {latestLgbm && <Bar dataKey="LightGBM" fill={chartColors.blue} maxBarSize={10} radius={[0,3,3,0]} isAnimationActive={false} />}
                {latestRf && <Bar dataKey="RandomForest" name="Random Forest" fill={chartColors.violet} maxBarSize={10} radius={[0,3,3,0]} isAnimationActive={false} />}
              </BarChart>
            </ResponsiveContainer>
          </div>
          <details className="mt-2 text-xs">
            <summary className="cursor-pointer font-semibold text-blue-700">Read exact comparison values</summary>
            <table className="mt-2 w-full text-left">
              <thead><tr><th>Metric</th>{latestLgbm && <th>LightGBM</th>}{latestRf && <th>Random Forest</th>}</tr></thead>
              <tbody>{comparisonData.map(row => (
                <tr key={row.metric} className="border-t border-slate-200">
                  <th className="py-1.5">{row.metric}</th>
                  {latestLgbm && <td>{row.LightGBM == null ? 'Unavailable' : row.LightGBM + '%'}</td>}
                  {latestRf && <td>{row.RandomForest == null ? 'Unavailable' : row.RandomForest + '%'}</td>}
                </tr>
              ))}</tbody>
            </table>
          </details>
        </ChartPanel>

        <ChartPanel title="Confusion matrix" description={'Counts of evaluated observations · ' + active.algorithm.replace(/_/g, ' ')}>
          <table className="matrix">
            <thead><tr><th scope="col">Actual ↓ / Predicted →</th><th scope="col">Healthy</th><th scope="col">Failure</th></tr></thead>
            <tbody>
              <tr><th scope="row">Healthy</th><td className="matrix-correct"><strong>{cm?.tn ?? '—'}</strong><small>True negative</small></td><td className="matrix-alert"><strong>{cm?.fp ?? '—'}</strong><small>False alarm</small></td></tr>
              <tr><th scope="row">Failure</th><td className="matrix-alert"><strong>{cm?.fn ?? '—'}</strong><small>Missed failure</small></td><td className="matrix-correct"><strong>{cm?.tp ?? '—'}</strong><small>Detected failure</small></td></tr>
            </tbody>
          </table>
          <p className="mt-3 text-sm text-slate-600">False-alarm rate <strong className="ml-1 text-slate-900">{display(me.false_alarm_rate)}</strong></p>
        </ChartPanel>
      </div>

      <div className="split-equal">
        <EvaluationCurve title="ROC curve" description={'AUC ' + (me.roc_auc?.toFixed(4) ?? 'unavailable')}
          points={me.roc_curve ?? []} x="fpr" y="tpr" xLabel="False-positive rate" yLabel="True-positive rate" color={chartColors.blue} />
        <EvaluationCurve title="Precision–recall curve" description={'Average precision ' + (averagePrecision(me)?.toFixed(4) ?? 'unavailable')}
          points={me.pr_curve ?? []} x="recall" y="precision" xLabel="Recall" yLabel="Precision" color={chartColors.violet} />
      </div>

      <FeatureChart title="Global SHAP feature importance" description="How much each feature influenced model outputs across evaluated observations."
        values={active.global_shap_json?.slice(0, 10) ?? []} />
    </div>
  );
};

function EvaluationCurve({ title, description, points, x, y, xLabel, yLabel, color }: {
  title: string; description: string; points: object[]; x: string; y: string; xLabel: string; yLabel: string; color: string;
}) {
  return (
    <ChartPanel title={title} description={description}>
      {points.length ? (
        <>
          <p className="text-xs font-medium text-slate-600">{yLabel}</p>
          <div className="chart-stage h-[225px]">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={points} accessibilityLayer margin={{ top: 7, right: 13 }}>
                <CartesianGrid stroke={chartColors.grid} vertical={false} />
                <XAxis type="number" dataKey={x} domain={[0, 1]} {...chartAxis} />
                <YAxis type="number" domain={[0, 1]} width={39} {...chartAxis} />
                <Tooltip cursor={lineCursor} content={<ChartTooltip labelFor={value => xLabel + ' ' + value} />} />
                <Line type="linear" dataKey={y} name={yLabel} stroke={color} strokeWidth={2.5} dot={false} isAnimationActive={false} />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <p className="text-center text-xs font-medium text-slate-600">{xLabel}</p>
        </>
      ) : <ChartEmpty>Curve data is unavailable for the selected model.</ChartEmpty>}
    </ChartPanel>
  );
}
