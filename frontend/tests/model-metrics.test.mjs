import assert from 'node:assert/strict';
import { test } from 'node:test';
import { averagePrecision } from '../src/modelMetrics.ts';

test('reads average precision stored under the older pr_auc field', () => {
  assert.equal(averagePrecision({ pr_auc: 0.098 }), 0.098);
  assert.equal(averagePrecision({ pr_auc: 0.0829 }), 0.0829);
});

test('prefers the current field and preserves missing values', () => {
  assert.equal(averagePrecision({ average_precision: 0, pr_auc: 0.098 }), 0);
  assert.equal(averagePrecision({ average_precision: null, pr_auc: 0.098 }), null);
  assert.equal(averagePrecision({}), null);
  assert.equal(averagePrecision(null), null);
});
