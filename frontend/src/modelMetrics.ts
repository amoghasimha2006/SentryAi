import type { ModelMetrics } from './types';

export type AveragePrecisionMetrics = Partial<Pick<ModelMetrics, 'average_precision' | 'pr_auc'>>;

export function averagePrecision(metrics?: AveragePrecisionMetrics | null): number | null {
  // Older SentryAI runs stored sklearn's average_precision_score as pr_auc.
  if (metrics?.average_precision !== undefined) return metrics.average_precision;
  return metrics?.pr_auc ?? null;
}
