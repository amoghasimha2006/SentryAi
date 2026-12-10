import { createContext, useContext, useEffect, useState, type ReactNode } from 'react';
import { apiRequest } from '../api/client';
import type { Dataset, TrainingRun } from '../types';

interface Selection {
  datasetId: number;
  runId?: number;
  modelId?: number;
}

interface Scope {
  datasets: Dataset[];
  dataset?: Dataset;
  runs: TrainingRun[];
  run?: TrainingRun;
  modelId?: number;
  selection: Selection;
  selectDataset: (id: number) => void;
  selectRun: (datasetId: number, runId?: number) => void;
  selectModel: (id?: number) => void;
  refresh: () => void;
  loading: boolean;
  error: string;
}

const ResultScope = createContext<Scope | null>(null);

export function ResultScopeProvider({ children }: { children: ReactNode }) {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [selection, setSelection] = useState<Selection>({ datasetId: 0 });
  const [history, setHistory] = useState<{ datasetId: number; runs: TrainingRun[] }>({ datasetId: 0, runs: [] });
  const [revision, setRevision] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const refresh = () => setRevision(value => value + 1);

  useEffect(() => {
    const controller = new AbortController();
    void apiRequest<Dataset[]>('/datasets', { signal: controller.signal }).then(list => {
      if (controller.signal.aborted) return;
      setDatasets(list);
      setError('');
      setSelection(current => list.some(dataset => dataset.id === current.datasetId)
        ? current
        : { datasetId: list.find(dataset => dataset.status === 'preprocessed')?.id ?? list[0]?.id ?? 0 });
    }).catch(error => {
      if (!controller.signal.aborted) setError(error.message);
    }).finally(() => {
      if (!controller.signal.aborted) setLoading(false);
    });
    return () => controller.abort();
  }, [revision]);

  const datasetId = selection.datasetId;
  const runs = history.datasetId === datasetId ? history.runs : [];
  const active = runs.some(run => ['queued', 'running'].includes(run.status));
  useEffect(() => {
    if (!datasetId) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const load = async () => {
      try {
        const next = await apiRequest<TrainingRun[]>(`/models/training-runs?dataset_id=${datasetId}`, {
          signal: controller.signal,
        });
        if (!controller.signal.aborted) {
          setHistory({ datasetId, runs: next });
          if (next.some(run => ['queued', 'running'].includes(run.status))) timer = setTimeout(load, 1500);
        }
      } catch (error) {
        if (!controller.signal.aborted) {
          setError(error instanceof Error ? error.message : 'Could not load training history.');
          if (active) timer = setTimeout(load, 3000);
        }
      }
    };
    void load();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [datasetId, revision, active]);

  const run = selection.runId ? runs.find(item => item.id === selection.runId) : runs[0];
  const models = [run?.lgbm_model, run?.rf_model].filter(model => model != null);
  const modelId = selection.modelId ?? models.find(model => model.is_active)?.id
    ?? models.find(model => model.algorithm === run?.recommended_algorithm)?.id;
  const scope: Scope = {
    datasets, dataset: datasets.find(dataset => dataset.id === datasetId), runs, run, modelId,
    selection, loading, error, refresh,
    selectDataset: id => setSelection({ datasetId: id }),
    selectRun: (id, runId) => setSelection(current => current.datasetId === id ? { datasetId: id, runId } : current),
    selectModel: id => setSelection(current => ({ ...current, runId: current.runId ?? run?.id, modelId: id })),
  };
  return <ResultScope.Provider value={scope}>{children}</ResultScope.Provider>;
}

export function useResultScope() {
  const scope = useContext(ResultScope);
  if (!scope) throw new Error('Dataset selection requires ResultScopeProvider.');
  return scope;
}

export function useScopedApi() {
  const { selection } = useResultScope();
  return function scopedRequest<T>(path: string, options?: RequestInit) {
    if (!selection.datasetId) return Promise.reject(new Error('Upload or select a dataset first.'));
    const query = new URLSearchParams({ dataset_id: String(selection.datasetId) });
    if (selection.runId) query.set('training_run_id', String(selection.runId));
    if (selection.modelId) query.set('model_version_id', String(selection.modelId));
    return apiRequest<T>(`${path}${path.includes('?') ? '&' : '?'}${query}`, options);
  };
}
