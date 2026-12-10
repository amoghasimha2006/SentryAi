import React from 'react';
import { Link } from 'react-router-dom';

export const AboutPage: React.FC = () => {
  const sections = [
    {
      title: 'What Predictive Maintenance Means',
      body: 'Predictive maintenance shifts storage operations from reactive replacement (waiting until a disk fails and triggers RAID rebuilds or downtime) to proactive risk estimation using historical operational telemetry.',
    },
    {
      title: 'Why HDD Failures Occur & What SMART Attributes Represent',
      body: 'Hard disk drives experience mechanical wear, media degradation, head instability, and thermal stress. Self-Monitoring, Analysis, and Reporting Technology (SMART) records indicators such as Reallocated Sectors (SMART 5), Power-On Hours (SMART 9), Uncorrectable Errors (SMART 187), Command Timeouts (SMART 188), Temperature (SMART 194), and Pending/Offline Uncorrectable Sectors (SMART 197/198).',
    },
    {
      title: 'How Backblaze Datasets & Preprocessing Work',
      body: 'SentryAI validates historical Backblaze telemetry and deduplicates daily drive observations. Chronologically ordered inputs support past-only rolling SMART features. Missing-value statistics and feature selection are fitted to the training cohort.',
    },
    {
      title: 'Avoiding Data Leakage',
      body: 'Random row-level splitting leaks future observations of a drive into training data. SentryAI uses a Drive-Aware Chronological Cohort Split so training and validation drives are 100% disjoint, and all imputers/encoders are fitted exclusively on the training split.',
    },
    {
      title: 'Why LightGBM & Random Forest Comparison',
      body: 'LightGBM and Random Forest both use class weighting. Compare them on average precision, failure recall, precision, ROC-AUC, and false-positive rate alongside the majority-class accuracy baseline.',
    },
    {
      title: 'How to interpret a risk score',
      body: 'The 0–100 score ranks relative risk within the selected prediction horizon. SentryAI analyzes historical drive observations. The score is uncalibrated and can inform maintenance alongside hardware inspection.',
    },
  ];

  return (
    <div className="page about-page">
      <header className="page-header"><div><h1>About SentryAI</h1><p>How historical drive observations become explainable maintenance recommendations.</p></div></header>
      <div className="about-layout">
        <aside className="about-guide surface p-5">
          <h2 className="text-base font-semibold">Work through the demo</h2>
          <ol className="mt-3 space-y-3 text-sm">
            <li><Link className="text-blue-700 hover:underline" to="/datasets">Prepare a dataset</Link></li>
            <li><Link className="text-blue-700 hover:underline" to="/training">Train the two models</Link></li>
            <li><Link className="text-blue-700 hover:underline" to="/performance">Compare evaluation results</Link></li>
            <li><Link className="text-blue-700 hover:underline" to="/monitoring">Inspect a drive</Link></li>
          </ol>
        </aside>
        <article className="surface about-article">
          {sections.map(section => <section key={section.title}><h2>{section.title}</h2><p>{section.body}</p></section>)}
        </article>
      </div>
    </div>
  );
};
