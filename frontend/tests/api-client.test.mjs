import assert from 'node:assert/strict';
import { test } from 'node:test';
import { apiRequest } from '../src/api/client.ts';

test('an aborted JSON body rejects instead of returning null to the dataset selector', async context => {
  context.mock.method(globalThis, 'fetch', async () => ({
    status: 200,
    ok: true,
    json: async () => {
      controller.abort();
      throw controller.signal.reason;
    },
  }));
  const previousLocalStorage = globalThis.localStorage;
  const previousSessionStorage = globalThis.sessionStorage;
  const storage = { getItem: () => null };
  Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: storage });
  Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, value: storage });
  context.after(() => {
    Object.defineProperty(globalThis, 'localStorage', { configurable: true, value: previousLocalStorage });
    Object.defineProperty(globalThis, 'sessionStorage', { configurable: true, value: previousSessionStorage });
  });
  const controller = new AbortController();
  await assert.rejects(apiRequest('/datasets', { signal: controller.signal }), { name: 'AbortError' });
});
