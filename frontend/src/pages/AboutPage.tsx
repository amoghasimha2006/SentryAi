import React from 'react';
import { ShieldAlert } from 'lucide-react';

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
      body: 'SentryAI ingests historical Backblaze Hard Drive Stats CSVs, validates schemas, deduplicates (serial_number, date) pairs, drops high-missingness or constant columns, applies strictly causal per-drive forward-fill (never backward-fill), computes lag deltas and rolling means, and removes any post-failure records.',
    },
    {
      title: 'Avoiding Data Leakage',
      body: 'Random row-level splitting leaks future observations of a drive into training data. SentryAI uses a Drive-Aware Chronological Cohort Split so training and validation drives are 100% disjoint, and all imputers/encoders are fitted exclusively on the training split.',
    },
    {
      title: 'Why LightGBM & Random Forest Comparison',
      body: 'LightGBM handles large tabular SMART datasets efficiently, captures non-linear attribute interactions, and supports class imbalance weighting (scale_pos_weight). Random Forest serves as a bagging baseline. Models are compared on PR-AUC, Failure-Class Recall, Precision, ROC-AUC, and False-Alarm Rate.',
    },
    {
      title: 'What Failure Probability Means & System Limitations',
      body: 'A predicted failure probability (scaled 0–100) estimates relative risk within the configured historical lookahead horizon—it is NOT a guaranteed failure date. Furthermore, SentryAI analyzes uploaded historical CSV datasets and does not monitor live physical drives unless hardware telemetry integration is connected.',
    },
  ];

  return (
    <div className="space-y-6 max-w-4xl">
      <div className="flex items-center gap-3">
        <div className="w-10 h-10 rounded-xl bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center">
          <ShieldAlert className="w-6 h-6 text-cyan-400" />
        </div>
        <div>
          <h1 className="text-2xl font-bold text-white">About SentryAI</h1>
          <p className="text-sm text-slate-400">Architecture, Machine Learning Methodology &amp; Transparency</p>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {sections.map((s) => (
          <div key={s.title} className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-2">
            <h2 className="text-sm font-semibold text-cyan-300">{s.title}</h2>
            <p className="text-xs text-slate-300 leading-relaxed">{s.body}</p>
          </div>
        ))}
      </div>
    </div>
  );
};
