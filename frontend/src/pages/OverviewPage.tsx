import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useResultScope, useScopedApi } from '../context/ResultScope';
import { ErrorBanner, LoadingState } from '../components/StateViews';
import { FailureChart, OverviewCard, OverviewEmpty, RiskByModel, RiskDonut, ShapChart } from '../components/OverviewCharts';
import { averagePrecision } from '../modelMetrics';
import type { ModelMetrics } from '../types';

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
    id: number;
    algorithm: string;
    metrics?: Partial<ModelMetrics> | null;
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

const decimal = (value?: number | null) => typeof value === 'number' && Number.isFinite(value) ? value.toFixed(3) : 'Unavailable';
const plural = (count: number, word: string) => `${count.toLocaleString()} ${word}${count === 1 ? '' : 's'}`;
const modelName = (algorithm: string) =>
  ({ lightgbm: 'LightGBM', random_forest: 'Random Forest' })[algorithm.toLowerCase()] ?? algorithm.replace(/_/g, ' ');

const STEPS = ['Build a Model', 'Fleet Risk', 'Model Evaluation'];

// Picking a model remounts this page (see Layout's outlet key), so remember where the reader was.
let returnTo: { modelId: number; scrollY: number } | null = null;

export const OverviewPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const { run, selectModel } = useResultScope();
  const [data, setData] = useState<OverviewData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [step, setStep] = useState(0);
  const analytics = useRef<HTMLElement>(null);

  useEffect(() => {
    scopedRequest<OverviewData>('/dashboard/overview')
      .then(setData)
      .catch((err) => setError(err.message || 'Failed to load dashboard overview.'))
      .finally(() => setLoading(false));
  }, []);

  useLayoutEffect(() => {
    if (!data || !returnTo || data.active_model?.id !== returnTo.modelId) return;
    window.scrollTo({ top: returnTo.scrollY, behavior: 'instant' });
    analytics.current?.querySelector<HTMLButtonElement>('[aria-pressed="true"][data-model]')?.focus({ preventScroll: true });
    returnTo = null;
  }, [data]);

  if (loading) return <div className="so-state"><LoadingState message="Loading fleet risk overview..." /></div>;
  if (error) return <div className="so-state"><ErrorBanner message={error} /></div>;
  if (!data) return <div className="so-state"><ErrorBanner message="The dashboard returned no data." /></div>;

  const { kpis, active_model: activeModel, charts, model_comparison: comparison } = data;

  const hasData = kpis.total_unique_drives > 0;
  const hasPredictions = charts.risk_distribution.some(entry => entry.value > 0);
  const scored = charts.risk_distribution.reduce((total, entry) => total + entry.value, 0);
  const metrics = activeModel?.metrics;
  const precision = averagePrecision(metrics);
  const training = ['queued', 'running'].includes(kpis.model_training_status);
  const processed = kpis.latest_processing_date ? new Date(kpis.latest_processing_date).toLocaleDateString() : null;
  const models = [run?.lgbm_model, run?.rf_model].filter(model => model != null);
  const shap = activeModel?.global_shap?.slice(0, 8) ?? [];

  // Where an empty widget sends the reader next.
  const next = hasData ? { to: '/training', label: 'Open training' } : { to: '/datasets', label: 'Open datasets' };

  const steps = [
    {
      text: !hasData ? 'This dataset has not been processed yet. Preprocess it to start building a model.'
        : activeModel ? `${processed ? `Dataset processed ${processed}. ` : ''}Run #${run?.id ?? '—'} trained ${plural(models.length, 'model')}; ${modelName(activeModel.algorithm)} is selected.`
        : `${processed ? `Dataset processed ${processed} with` : 'This dataset has'} ${plural(kpis.total_records_analyzed, 'record')}. ${training ? 'Training is in progress.' : 'No trained models yet.'}`,
      link: hasData ? { to: '/training', label: 'Build model →' } : { to: '/datasets', label: 'Open datasets →' },
    },
    {
      text: hasPredictions
        ? `${plural(scored, 'scored drive')}: ${kpis.high_risk_drives} high, ${kpis.medium_risk_drives} medium and ${kpis.low_risk_drives} low risk.`
        : 'No drives are scored yet. Fleet risk appears after a training run scores them.',
      link: hasData ? { to: '/monitoring', label: 'View drives ↗' } : { to: '/datasets', label: 'Open datasets →' },
    },
    {
      text: activeModel
        ? `${modelName(activeModel.algorithm)}: ${percentage(precision)} average precision, ${percentage(metrics?.recall)} recall, ${decimal(metrics?.f1_score)} F1, ${decimal(metrics?.roc_auc)} ROC AUC.`
        : 'There is nothing to evaluate yet. Train a model on this dataset first.',
      link: activeModel ? { to: '/performance', label: 'Open evaluation ↗' } : { to: next.to, label: `${next.label} →` },
    },
  ];

  const pickModel = (modelId: number) => {
    if (modelId === activeModel?.id) return;
    returnTo = { modelId, scrollY: window.scrollY };
    selectModel(modelId);
  };

  const scrollToAnalytics = () => analytics.current?.scrollIntoView({
    behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth',
  });

  return (
    <>
      <section className="so-hero">
        <div className="so-copy">
          <h1 className="so-title"><span>Fleet </span><span>Overview</span></h1>
          <ol>
            {steps.map((item, index) => (
              <li key={STEPS[index]} className={step === index ? 'so-step is-open' : 'so-step'}>
                <button type="button" className="so-step-head" aria-expanded={step === index} onClick={() => setStep(index)}>
                  <em>0{index + 1}</em><span>{STEPS[index]}</span>
                </button>
                <div className="so-step-body">
                  <div><p>{item.text}</p><Link to={item.link.to} className="so-pill so-pill-solid">{item.link.label}</Link></div>
                </div>
              </li>
            ))}
          </ol>
        </div>

        <div className="so-stage">
          <div className="so-art">
            <div className="so-shadow" />
            <div className="so-float"><img src="/datacenter-hero.png" alt="Opened hard disk drive showing its platter and read arm" /></div>
          </div>
          <button type="button" className="so-scroll" aria-label="Scroll down to analytics" onClick={scrollToAnalytics}>
            <svg viewBox="0 0 104 104" aria-hidden="true">
              <defs><path id="so-arc" d="M18 52a34 34 0 0 1 68 0" /></defs>
              <text><textPath href="#so-arc" startOffset="50%" textAnchor="middle">SCROLL DOWN</textPath></text>
              <path d="M52 46v20m-6-6l6 6 6-6" fill="none" stroke="#fff" strokeWidth="1.5" />
            </svg>
          </button>
        </div>

        <div className="so-stats" aria-live="polite">
          <article className="so-tile so-glass">
            <div className="so-num">{precision != null ? <>{(precision * 100).toFixed(2)}<sup>%</sup></> : '—'}</div>
            <div className="so-label">Model average precision</div>
            <div className="so-sub">{activeModel ? `${modelName(activeModel.algorithm)} · ${percentage(metrics?.accuracy)} accuracy` : kpis.model_training_status.replace(/_/g, ' ')}</div>
          </article>
          <article className="so-tile so-glass">
            <div className="so-num">{hasPredictions ? kpis.high_risk_drives.toLocaleString() : '—'}</div>
            <div className="so-label">High-risk drives</div>
            <div className="so-sub">{hasPredictions ? `${kpis.medium_risk_drives} medium · ${kpis.low_risk_drives} low` : 'No predictions yet'}</div>
          </article>
          <article className="so-tile so-glass so-records">
            <div>
              <div className="so-num">{kpis.total_records_analyzed.toLocaleString()}</div>
              <div className="so-label">Records analyzed</div>
              <div className="so-sub">{processed ? `Processed ${processed}` : 'No dataset processed yet'}</div>
            </div>
            <div>
              <div className="so-num">{kpis.total_unique_drives.toLocaleString()}</div>
              <div className="so-label">Unique drives</div>
              <div className="so-sub">{plural(kpis.active_alerts, 'active alert')}</div>
            </div>
          </article>
        </div>
      </section>

      <section ref={analytics} className="so-bento" aria-label="Fleet analytics">
        {!hasData ? (
          <OverviewCard span={12} title="Start with sample data">
            <OverviewEmpty title="Nothing processed yet" text="Load or upload a dataset, preprocess it, and train a model to populate this view." link={next} />
          </OverviewCard>
        ) : (
          <>
            <OverviewCard span={7} title="Observed failures over time" description="Daily recorded failures in the selected historical dataset.">
              <FailureChart data={charts.failure_trends} />
            </OverviewCard>

            <OverviewCard span={5} title="Predicted fleet risk" description="Risk groups for drives scored by the selected model.">
              {hasPredictions ? <RiskDonut data={charts.risk_distribution} />
                : <OverviewEmpty title="No scored drives" text="Train a model on this dataset to see the predicted risk mix." link={next} />}
            </OverviewCard>

            <OverviewCard span={7} title="Risk by drive model" description="Counts of scored drives grouped by hardware model.">
              {charts.risk_by_model.length ? <RiskByModel data={charts.risk_by_model} />
                : <OverviewEmpty title="No risk breakdown yet" text="Drive models are grouped here once drives have been scored." link={next} />}
            </OverviewCard>

            <OverviewCard span={5} title="Top contributors across drives" description="Global SHAP importance for the selected model.">
              {shap.length ? <ShapChart values={shap} />
                : activeModel ? <OverviewEmpty title="SHAP importance unavailable" text={`Global SHAP values are not available for this ${modelName(activeModel.algorithm)} run.`} link={next} />
                : <OverviewEmpty title="No model to explain" text="SHAP importance needs a trained model." link={next} />}
            </OverviewCard>

            <OverviewCard span={12} title="Model comparison"
              description={models.length ? comparison?.selection_rationale ?? `Run #${run?.id} · select a model to update the page` : 'No trained models yet'}
              action={models.length > 0 && <Link to="/performance" className="so-pill so-pill-line">Open evaluation ↗</Link>}>
              {models.length ? (
                <div className="so-table-wrap">
                  <table className="so-compare">
                    <thead><tr>{['Model', 'Average precision', 'Accuracy', 'Precision', 'Recall', 'F1', 'ROC AUC'].map(name => <th scope="col" key={name}>{name}</th>)}</tr></thead>
                    <tbody>
                      {models.map(model => {
                        const values = model.metrics_json;
                        const selected = model.id === activeModel?.id;
                        const average = averagePrecision(values);
                        return (
                          <tr key={model.id} className={selected ? 'is-active' : undefined}>
                            <td>
                              <button type="button" data-model aria-pressed={selected} onClick={() => pickModel(model.id)}>{modelName(model.algorithm)}</button>
                              {selected && <span className="so-badge">Selected</span>}
                            </td>
                            <td><span className="so-meter" aria-hidden="true"><i style={{ width: `${(average ?? 0) * 100}%` }} /></span>{percentage(average, 2)}</td>
                            <td>{percentage(values.accuracy)}</td>
                            <td>{percentage(values.precision)}</td>
                            <td>{percentage(values.recall)}</td>
                            <td>{decimal(values.f1_score)}</td>
                            <td>{decimal(values.roc_auc)}</td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              ) : <OverviewEmpty title={training ? 'Training in progress' : 'No trained models yet'} text="Once a training run finishes, its models are compared side by side here." link={next} />}
            </OverviewCard>
          </>
        )}
      </section>
    </>
  );
};
