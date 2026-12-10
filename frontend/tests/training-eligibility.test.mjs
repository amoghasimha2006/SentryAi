import assert from 'node:assert/strict';
import { test } from 'node:test';
import { trainingDataWarning } from '../src/trainingEligibility.ts';

const run = (start, end, positives, negatives) => ({
  status: 'completed',
  date_range_start: start,
  date_range_end: end,
  imbalance_summary_json: {
    prediction_horizon_days: 14,
    horizon_positive_records: positives,
    horizon_negative_records: negatives,
  },
});

test('single-day data lacks history at any supported horizon', () => {
  const snapshot = run('2024-03-30', '2024-03-30', 0, 0);
  assert.match(trainingDataWarning(snapshot, 1), /one day.*multi-day/i);
});

test('label counts apply only to the horizon used during preprocessing', () => {
  const data = run('2024-01-01', '2024-03-30', 0, 10);
  assert.match(trainingDataWarning(data, 14), /no readings before a recorded failure/i);
  assert.equal(trainingDataWarning(data, 7), undefined);
  assert.match(trainingDataWarning(run('2024-01-01', '2024-03-30', 10, 0), 14), /follow-up/i);
});

test('valid summaries and older uploads without counts can proceed', () => {
  assert.equal(trainingDataWarning(run('2024-01-01', '2024-03-30', 10, 10), 14), undefined);
  assert.equal(trainingDataWarning({ status: 'completed', imbalance_summary_json: {} }, 14), undefined);
});
