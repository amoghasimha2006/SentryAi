import type { ProcessingRun } from './types';

type LabelSummary = Pick<ProcessingRun, 'status' | 'date_range_start' | 'date_range_end' | 'imbalance_summary_json'>;

export function trainingDataWarning(run: LabelSummary | null | undefined, horizonDays: number): string | undefined {
  if (run?.status !== 'completed') return;
  if (run.date_range_start && run.date_range_start === run.date_range_end) {
    return 'This dataset covers one day. Select a multi-day dataset such as data_Q1_2024 with readings before failures and enough follow-up for drives that did not fail.';
  }

  const summary = run.imbalance_summary_json;
  if (summary?.prediction_horizon_days !== horizonDays) return;
  if (summary.horizon_positive_records === 0) {
    return `This dataset has no readings before a recorded failure within the ${horizonDays}-day prediction window. Select a dataset with earlier readings for drives that later failed.`;
  }
  if (summary.horizon_negative_records === 0) {
    return `This dataset has no examples with ${horizonDays} days of failure-free follow-up. Select a dataset with longer drive histories.`;
  }
}
