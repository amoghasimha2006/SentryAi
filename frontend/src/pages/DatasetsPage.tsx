import { ChartEmpty, ChartTooltip, chartAxis, chartColors, shortLabel, smartLabel } from '../components/Charts';
import { RemoveDatasetDialog } from '../components/RemoveDatasetDialog';
import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  CheckCircle2,
  Cpu,
  Database,
  Eye,
  FileArchive,
  FileSpreadsheet,
  Play,
  Sparkles,
  Trash2,
  Upload,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { apiRequest, getStoredToken } from '../api/client';
import { useResultScope } from '../context/ResultScope';
import { Dataset } from '../types';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

function uploadWithProgress(
  url: string,
  formData: FormData,
  onProgress: (pct: number) => void
): Promise<any> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    const token = getStoredToken();
    if (token) xhr.setRequestHeader('Authorization', `Bearer ${token}`);

    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) {
        onProgress(Math.min(99, Math.floor((e.loaded / e.total) * 100)));
      }
    };
    xhr.upload.onload = () => onProgress(100);

    xhr.onload = () => {
      let parsed: any = null;
      try {
        parsed = JSON.parse(xhr.responseText);
      } catch {
        parsed = null;
      }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(parsed);
      } else {
        reject(new Error(parsed?.detail?.message || parsed?.detail || xhr.statusText || 'Upload failed'));
      }
    };
    xhr.onerror = () => reject(new Error('Network error during file upload.'));
    xhr.send(formData);
  });
}

export const DatasetsPage: React.FC = () => {
  const scope = useResultScope();
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const previewRequest = useRef<AbortController | null>(null);
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadingSample, setLoadingSample] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Dataset Upload state
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);

  // Preprocessing config state
  const [missingStrategy, setMissingStrategy] = useState('median');
  const [dropDuplicates, setDropDuplicates] = useState(true);
  const [chunkSize, setChunkSize] = useState(100000);
  const [systemMem, setSystemMem] = useState<{
    total_ram_gb: number;
    available_ram_gb: number;
    used_ram_pct: number;
    recommended_chunk_size: number;
  } | null>(null);

  // Inspection / Preview state
  const [preview, setPreview] = useState<{
    datasetId: number;
    selected_sheet?: string | null;
    sheet_names: string[];
    columns: string[];
    rows: any[];
    offset: number;
    has_more: boolean;
  } | null>(null);
  const [inspectingId, setInspectingId] = useState<number | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<Dataset | null>(null);
  const previewRegion = useRef<HTMLDivElement | null>(null);
  const inspectionRegion = useRef<HTMLDivElement | null>(null);
  const previewDatasetId = preview?.datasetId;

  useEffect(() => {
    if (previewDatasetId != null) previewRegion.current?.scrollIntoView({ block: 'start' });
  }, [previewDatasetId]);

  useEffect(() => {
    if (inspectingId != null) inspectionRegion.current?.scrollIntoView({ block: 'start' });
  }, [inspectingId]);

  const loadDatasets = async () => {
    try {
      const [list, mem] = await Promise.all([
        apiRequest<Dataset[]>('/datasets'),
        apiRequest<any>('/datasets/system-memory').catch(() => null),
      ]);
      setDatasets(list);
      if (mem) setSystemMem(mem);
      setError('');
    } catch (err: any) {
      setError(err.message || 'Failed to load datasets.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadDatasets();
  }, []);

  useEffect(() => {
    if (datasets.length && !datasets.some(dataset => dataset.status === 'preprocessing')) scope.refresh();
    const anyRunning = datasets.some((d) => d.status === 'preprocessing');
    if (!anyRunning) return;
    const id = setInterval(loadDatasets, 1500);
    return () => clearInterval(id);
  }, [datasets]);

  const handleDatasetFilesChosen = (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const arr = Array.from(fileList);
    setSelectedFiles(arr);
    if (!name.trim()) {
      setName(arr[0].name.replace(/\.(csv\.gz|csv|xlsx|xls|zip)$/i, ''));
    }
  };

  const handleUploadDataset = async (e: React.FormEvent) => {
    e.preventDefault();
    if (selectedFiles.length === 0 || !name.trim()) {
      setError('Provide a dataset name and select at least one CSV, XLSX, XLS, or ZIP file.');
      return;
    }
    setUploading(true);
    setUploadPct(0);
    setError('');
    setNotice('');
    try {
      const form = new FormData();
      form.append('name', name.trim());
      if (description.trim()) form.append('description', description.trim());
      selectedFiles.forEach((f) => form.append('files', f));

      const created = await uploadWithProgress('/api/v1/datasets/upload', form, setUploadPct);
      setName('');
      setDescription('');
      setSelectedFiles([]);
      scope.selectDataset(created.id);
      scope.refresh();
      setNotice(created.reused_dataset ? 'Matching dataset found. Open its saved results or train using the same configuration.' :
        `Uploaded "${created.name}" (${created.source_format.toUpperCase()}, ${created.row_count.toLocaleString()} rows, ${created.column_count} columns).`
      );
      await loadDatasets();
    } catch (err: any) {
      await loadDatasets();
      scope.refresh();
      setError(err.message || 'Dataset upload failed.');
    } finally {
      setUploading(false);
      setUploadPct(0);
    }
  };

  const handleLoadSample = async () => {
    if (loadingSample) return;
    setLoadingSample(true);
    setError('');
    setNotice('');
    try {
      const ds = await apiRequest<Dataset>('/datasets/load-sample', { method: 'POST' });
      scope.selectDataset(ds.id);
      scope.refresh();
      setNotice(`Loaded sample dataset "${ds.name}".`);
      await loadDatasets();
    } catch (err: any) {
      setError(err.message || 'Failed to load sample dataset.');
    } finally {
      setLoadingSample(false);
    }
  };

  const handleSelectSheet = async (datasetId: number, sheetName: string) => {
    setError('');
    try {
      await apiRequest(`/datasets/${datasetId}/select-sheet`, {
        method: 'POST',
        body: JSON.stringify({ sheet_name: sheetName }),
      });
      await loadDatasets();
      if (preview?.datasetId === datasetId) {
        await handlePreview(datasetId, sheetName);
      }
    } catch (err: any) {
      setError(err.message || 'Failed to switch Excel sheet.');
    }
  };

  const handlePreprocess = async (datasetId: number) => {
    setError('');
    setNotice('');
    try {
      await apiRequest(`/datasets/${datasetId}/preprocess`, {
        method: 'POST',
        body: JSON.stringify({
          missing_strategy: missingStrategy,
          missing_threshold: 0.6,
          drop_duplicates: dropDuplicates,
          chunk_size: chunkSize,
        }),
      });
      await loadDatasets();
    } catch (err: any) {
      setError(err.message || 'Failed to start preprocessing.');
    }
  };

  const handlePreview = async (datasetId: number, sheet?: string, offset = 0) => {
    previewRequest.current?.abort();
    const controller = new AbortController();
    previewRequest.current = controller;
    setPreview(previous => previous?.datasetId === datasetId ? previous : null);
    setError('');
    try {
      const q = sheet ? `&sheet=${encodeURIComponent(sheet)}` : '';
      const res = await apiRequest<any>(`/datasets/${datasetId}/preview?limit=15&offset=${offset}${q}`, { signal: controller.signal });
      setPreview({
        datasetId,
        selected_sheet: res.selected_sheet,
        sheet_names: res.sheet_names || [],
        columns: res.columns,
        rows: res.rows,
        offset: res.offset,
        has_more: res.has_more,
      });
    } catch (err: any) {
      if (!controller.signal.aborted) setError(err.message || 'Failed to preview dataset.');
    }
  };

  const handleRemoved = (datasetId: number) => {
    if (preview?.datasetId === datasetId) setPreview(null);
    if (inspectingId === datasetId) setInspectingId(null);
    void loadDatasets();
  };

  const inspectedDataset = datasets.find((d) => d.id === inspectingId) || null;
  const filteredDatasets = datasets.filter(ds => ds.name.toLowerCase().includes(search.trim().toLowerCase()) &&
    (!statusFilter || ds.status === statusFilter || ds.latest_training_status === statusFilter));
  const missingChartData = (inspectedDataset?.inspection_summary_json?.column_profiles || [])
    .slice()
    .sort((a, b) => b.missing_pct - a.missing_pct)
    .slice(0, 12);

  return (
    <div className="page datasets-page">
      <header className="page-header">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Datasets</h1>
          <p className="text-sm text-slate-600 mt-0.5">
            Upload historical drive telemetry, inspect its quality, and prepare it for training.
          </p>
        </div>
        <button
          onClick={handleLoadSample}
          disabled={loadingSample}
          className="button-secondary"
        >
          <Sparkles className="w-4 h-4" />
          <span>{loadingSample ? 'Loading sample…' : 'Load sample data'}</span>
        </button>
      </header>

      {error && <ErrorBanner message={error} />}
      {notice && (
        <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 text-sm">
          {notice}
        </div>
      )}

      <div className="dataset-layout">
      <aside className="dataset-intake">
        <form
          onSubmit={handleUploadDataset}
          className="surface dataset-upload space-y-4"
        >
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-slate-900 flex items-center gap-2">
              <FileArchive className="w-4 h-4 text-blue-700" />
              <span>Upload Dataset</span>
            </h2>
            <span className="text-xs text-slate-600">
              CSV, CSV.GZ, Excel, or ZIP
            </span>
          </div>

          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragActive(true);
            }}
            onDragLeave={() => setDragActive(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragActive(false);
              handleDatasetFilesChosen(e.dataTransfer.files);
            }}
            className={`border-2 border-dashed rounded-xl p-6 text-center transition-colors ${
              dragActive ? 'border-cyan-400 bg-blue-50' : 'border-slate-300 bg-slate-50 hover:border-slate-600'
            }`}
          >
            <Upload className="w-7 h-7 text-blue-700 mx-auto mb-2" />
            <p className="text-sm text-slate-800 font-medium">
              Drop telemetry files here
            </p>
            <p className="text-xs text-slate-600 mt-1">
              Choose one or more files.
            </p>
            <label className="button-secondary mt-3 cursor-pointer focus-within:outline focus-within:outline-2 focus-within:outline-blue-600">
              Browse Dataset Files
              <input
                type="file"
                multiple
                accept=".csv,.gz,.xlsx,.xls,.zip"
                className="sr-only"
                onChange={(e) => handleDatasetFilesChosen(e.target.files)}
              />
            </label>
            {selectedFiles.length > 0 && (
              <p className="mt-2 text-xs text-emerald-800 font-mono">
                Selected ({selectedFiles.length}): {selectedFiles.map((f) => f.name).join(', ')}
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-3">
            <input
              type="text" aria-label="Dataset name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              placeholder="Dataset Name (e.g., Backblaze Q4 2024)"
              className="px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
            <input
              type="text" aria-label="Dataset description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description or source notes"
              className="px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <button
              type="submit"
              disabled={uploading}
              className="button-primary"
            >
              <Upload className="w-4 h-4" />
              <span>{!uploading ? 'Upload & Inspect Dataset' : uploadPct < 100
                ? `Uploading ${uploadPct}%…`
                : selectedFiles.some(file => file.name.toLowerCase().endsWith('.zip'))
                  ? 'Extracting and validating…' : 'Inspecting dataset…'}</span>
            </button>
          </div>

          {uploading && (
            <div className="space-y-2">
              <progress className="dataset-progress" value={uploadPct < 100 ? uploadPct : undefined} max={100}
                aria-label={uploadPct < 100 ? 'File upload progress' : 'Dataset validation in progress'} />
              {uploadPct >= 100 && (
                <p role="status" className="text-xs text-slate-600">File received. Keep this tab open while SentryAI checks the files and prepares the dataset for preview.</p>
              )}
            </div>
          )}
        </form>

      {/* Preprocessing Strategy & Memory Bar */}
      <section className="surface p-4 text-xs">
        <h2 className="mb-3 text-sm font-bold">Preprocessing settings</h2>
        <div className="grid gap-2.5">
          <select
            aria-label="Missing value strategy"
            value={missingStrategy}
            onChange={(e) => setMissingStrategy(e.target.value)}
            className="select-control w-full"
          >
            <option value="causal_ffill">Per-drive forward fill within each chunk</option>
            <option value="median">Train-Split Median Imputation</option>
            <option value="zero">Zero Imputation</option>
            <option value="drop_rows">Drop Rows with Missing Features</option>
          </select>
          <select
            aria-label="Preprocessing chunk size"
            value={chunkSize}
            onChange={(e) => setChunkSize(Number(e.target.value))}
            className="select-control w-full"
          >
            <option value={50000}>50,000 rows / chunk (Low RAM)</option>
            <option value={100000}>100,000 rows / chunk (Default)</option>
            <option value={150000}>150,000 rows / chunk</option>
            <option value={250000}>250,000 rows / chunk (High RAM)</option>
          </select>
          <label className="flex items-center gap-2 text-slate-700 cursor-pointer">
            <input
              type="checkbox"
              checked={dropDuplicates}
              onChange={(e) => setDropDuplicates(e.target.checked)}
              className="rounded border-slate-300 bg-slate-50 text-blue-700"
            />
            Deduplicate (serial_number, date)
          </label>
        </div>
        {systemMem && (
          <div className="mt-3 text-slate-700">
            RAM: <span className="text-emerald-800">{systemMem.available_ram_gb} GB avail</span> / {systemMem.total_ram_gb} GB
          </div>
        )}
      </section>
      </aside>
      <section className="dataset-history" aria-label="Dataset history">
      <div className="toolbar">
        <h2 className="mr-auto text-lg font-semibold text-slate-900">Dataset History</h2>
        <input type="search" aria-label="Search datasets" placeholder="Search datasets" value={search}
          onChange={event => setSearch(event.target.value)} className="rounded-lg border border-slate-300 bg-slate-50 p-2 text-sm" />
        <select aria-label="Filter dataset status" value={statusFilter} onChange={event => setStatusFilter(event.target.value)}
          className="select-control">
          <option value="">Any status</option><option value="preprocessed">Ready</option>
          <option value="uploaded">Uploaded</option><option value="preprocessing">Preprocessing</option>
          <option value="completed">Training completed</option><option value="partially_failed">Partially failed</option>
          <option value="failed">Failed</option>
        </select>
      </div>
      {loading ? (
        <LoadingState message="Loading datasets..." />
      ) : filteredDatasets.length === 0 ? (
        <EmptyState
          title={datasets.length ? "No matching datasets" : "No datasets yet"}
          description={datasets.length ? "Try another search or status." : "Load the built-in sample for a quick demo, or upload your own telemetry file."}
        />
      ) : (
        <div className="surface record-list">
          {filteredDatasets.map((ds) => {
            const run = ds.latest_processing_run;
            const insp = ds.inspection_summary_json || {};
            return (
              <article key={ds.id} className="record-row dataset-entry space-y-3">
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <Database className="w-4 h-4 text-blue-700" />
                      <h3 className="text-base font-semibold text-slate-900">{ds.name}</h3>
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-blue-800 text-[11px] font-mono uppercase">
                        {ds.source_format}
                      </span>
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase ${
                          ds.status === 'preprocessed'
                            ? 'bg-emerald-500/15 text-emerald-800'
                            : ds.status === 'preprocessing'
                            ? 'bg-blue-100 text-blue-800'
                            : ds.status === 'failed'
                            ? 'bg-rose-500/15 text-rose-800'
                            : 'bg-slate-100 text-slate-700'
                        }`}
                      >
                        {ds.status}
                      </span>
                      {insp.backblaze_detected && (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 text-[11px]">
                          Backblaze SMART Detected ({insp.smart_columns_count} SMART cols)
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-600 mt-1">
                      Source: <span className="font-mono text-slate-700">{ds.filenames_json.join(', ')}</span> • Uploaded {new Date(ds.created_at).toLocaleString()} • {(ds.file_size_bytes / (1024 * 1024)).toFixed(2)} MB
                      {ds.extracted_csv_count > 0 ? ` • ${ds.extracted_csv_count} CSV(s) extracted from ZIP` : ''}
                    </p>
                    {ds.error_message && <p className="mt-2 text-xs text-rose-800">{ds.error_message}</p>}
                    <p className="mt-1 text-xs text-slate-600">
                      {ds.training_run_count} training runs
                      {ds.latest_training_status && ` · Latest: ${ds.latest_training_status.replace(/_/g, ' ')}`}
                      {ds.latest_training_at && ` · ${new Date(ds.latest_training_at).toLocaleString()}`}
                    </p>
                    {ds.saved_algorithms.length > 0 && <p className="mt-1 text-xs text-emerald-800">
                      Previously trained — saved results available. {ds.saved_algorithms.join(', ')}
                    </p>}
                    {ds.source_format === 'zip' && insp.extracted_filenames && insp.extracted_filenames.length > 0 && (
                      <div className="mt-2 text-[11px] text-slate-600 flex flex-wrap items-center gap-1.5">
                        <span className="text-blue-800 font-medium">Extracted CSVs:</span>
                        {insp.extracted_filenames.slice(0, 8).map((fn) => (
                          <span key={fn} className="px-1.5 py-0.5 rounded bg-slate-50 border border-slate-200 font-mono text-slate-700">
                            {fn}
                          </span>
                        ))}
                        {insp.extracted_filenames.length > 8 && (
                          <span className="text-slate-600">+{insp.extracted_filenames.length - 8} more</span>
                        )}
                        {insp.schema_compatibility?.strategy && (
                          <span className="ml-1 px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                            Schema: {insp.schema_compatibility.strategy}
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {ds.sheet_names_json?.length > 1 && (
                      <div className="flex items-center gap-1.5 text-xs">
                        <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-800" />
                        <select
                          aria-label="Excel sheet"
                          value={ds.selected_sheet || ds.sheet_names_json[0]}
                          onChange={(e) => handleSelectSheet(ds.id, e.target.value)}
                          className="select-control select-control--compact"
                        >
                          {ds.sheet_names_json.map((sh) => (
                            <option key={sh} value={sh}>{sh}</option>
                          ))}
                        </select>
                      </div>
                    )}
                    <button
                      onClick={() => setInspectingId(inspectingId === ds.id ? null : ds.id)}
                      className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-blue-50 text-xs text-slate-800"
                    >
                      {inspectingId === ds.id ? 'Hide Health' : 'Column Health'}
                    </button>
                    <button
                      onClick={() => handlePreview(ds.id, ds.selected_sheet || undefined)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-blue-50 text-xs text-slate-800"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>Preview</span>
                    </button>
                    <button
                      disabled={ds.status === 'preprocessing'}
                      onClick={() => handlePreprocess(ds.id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-700 hover:bg-blue-800 disabled:opacity-50 text-xs font-semibold text-white"
                    >
                      <Play className="w-3.5 h-3.5" />
                      <span>{ds.status === 'preprocessing' ? 'Processing...' : 'Preprocess'}</span>
                    </button>
                    {ds.status === 'preprocessed' && (
                      <Link
                        to="/training"
                        onClick={() => scope.selectDataset(ds.id)}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white"
                      >
                        <Cpu className="w-3.5 h-3.5" />
                        <span>{ds.training_run_count ? 'Training history' : 'Train model'}</span>
                      </Link>
                    )}
                    <button
                      onClick={() => setDeleteCandidate(ds)}
                      className="p-1.5 rounded-lg bg-slate-100 hover:bg-rose-50 text-slate-600 hover:text-rose-400"
                      aria-label="Delete dataset"
                      title="Delete dataset"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* Dataset Health Summary Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-3 xl:grid-cols-4 gap-3 bg-slate-50 border border-slate-200 rounded-lg p-3 text-xs">
                  <div><p className="text-slate-600">Rows</p><p className="font-bold text-slate-900">{(insp.row_count ?? ds.row_count).toLocaleString()}</p></div>
                  <div><p className="text-slate-600">Columns</p><p className="font-bold text-slate-900">{insp.column_count ?? ds.column_count}</p></div>
                  <div><p className="text-slate-600">Missing Cells</p><p className="font-bold text-amber-900">{(insp.missing_values_count ?? 0).toLocaleString()}</p></div>
                  <div><p className="text-slate-600">Duplicates</p><p className="font-bold text-slate-900">{(insp.duplicate_rows_count ?? 0).toLocaleString()}</p></div>
                  <div><p className="text-slate-600">Infinite Vals</p><p className="font-bold text-slate-900">{insp.infinite_values_count ?? 0}</p></div>
                  <div><p className="text-slate-600">Failed Drives</p><p className="font-bold text-rose-800">{insp.failed_drives_count ?? 0}</p></div>
                  <div><p className="text-slate-600">Healthy Drives</p><p className="font-bold text-emerald-800">{insp.healthy_drives_count ?? 0}</p></div>
                  <div><p className="text-slate-600">Target Col</p><p className="font-mono font-bold text-blue-800">{insp.target_column || 'N/A'}</p></div>
                </div>
                {insp.inspected_sample_rows != null && insp.inspected_sample_rows < (insp.row_count ?? ds.row_count) && (
                  <p className="text-xs text-slate-600">
                    Missing cells, duplicates, and infinite values are based on the first {insp.inspected_sample_rows.toLocaleString()} rows.
                  </p>
                )}

                {insp && (insp as any).memory_profile?.memory_warning && (
                  <div className="text-xs bg-amber-500/10 border border-amber-500/30 text-amber-900 rounded-lg px-3 py-2">
                    {(insp as any).memory_profile.memory_warning}
                  </div>
                )}

                {run && run.status === 'running' && (
                  <div className="space-y-1">
                    <div className="flex justify-between text-xs text-blue-800">
                      <span>{run.current_stage}</span>
                      <span>{run.progress_pct}%</span>
                    </div>
                    <progress className="dataset-progress" value={run.progress_pct} max={100} aria-label="Dataset preprocessing progress" />
                  </div>
                )}

                {run && run.status === 'completed' && (
                  <div className="flex flex-wrap items-center gap-4 text-xs text-emerald-800 bg-emerald-500/5 border border-emerald-500/20 rounded-lg px-3 py-2">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>
                      Preprocessed: {run.final_training_rows.toLocaleString()} prepared rows • {run.selected_features_json.length} selected features •{' '}
                      {run.removed_features_json.length} excluded/dropped columns
                    </span>
                  </div>
                )}

                {ds.error_message && <ErrorBanner message={ds.error_message} />}
              </article>
            );
          })}
        </div>
      )}

      </section>
      </div>

      {/* Column Health & Missing-Value Visualization */}
      {inspectedDataset && (
        <div ref={inspectionRegion} className="surface scroll-mt-20 p-5 space-y-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">
              Column Inspection &amp; Missing Values ({inspectedDataset.name})
            </h3>
            <button onClick={() => setInspectingId(null)} className="text-xs text-slate-600 hover:text-blue-900">Close</button>
          </div>

          {missingChartData.length > 0 ? (
            <div className="chart-stage" style={{ height: Math.max(180, missingChartData.length * 25 + 28) }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={missingChartData} layout="vertical" accessibilityLayer margin={{ right: 14 }}>
                  <CartesianGrid stroke={chartColors.grid} horizontal={false} />
                  <XAxis type="number" domain={[0,100]} {...chartAxis} unit="%" />
                  <YAxis type="category" dataKey="name" {...chartAxis} width={130} tickFormatter={v => shortLabel(smartLabel(v),18)} />
                  <Tooltip cursor={false} content={<ChartTooltip unit="%" labelFor={smartLabel} />} />
                  <Bar dataKey="missing_pct" name="Missing" fill={chartColors.violet} maxBarSize={13} radius={[0,3,3,0]} isAnimationActive={false} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : <ChartEmpty>No column profile is available.</ChartEmpty>}

          <div className="table-frame max-h-64 overflow-y-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600 sticky top-0">
                <tr>
                  <th className="px-3 py-2">Column</th>
                  <th className="px-3 py-2">Role</th>
                  <th className="px-3 py-2">Dtype</th>
                  <th className="px-3 py-2">Missing</th>
                  <th className="px-3 py-2">Missing %</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {(inspectedDataset.inspection_summary_json?.column_profiles || []).map((col) => (
                  <tr key={col.name}>
                    <td className="px-3 py-1.5 font-mono text-blue-800">{col.name}</td>
                    <td className="px-3 py-1.5 uppercase text-slate-700">{col.role}</td>
                    <td className="px-3 py-1.5 font-mono text-slate-600">{col.dtype}</td>
                    <td className="px-3 py-1.5">{col.missing_count.toLocaleString()}</td>
                    <td className="px-3 py-1.5">{col.missing_pct}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Preview Table */}
      {preview && (
        <div ref={previewRegion} className="surface scroll-mt-20 p-5 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Dataset Preview {preview.selected_sheet && ` · ${preview.selected_sheet}`}
            </h3>
            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-700">
              <button className="button-secondary" disabled={!preview.offset} onClick={() => handlePreview(preview.datasetId, preview.selected_sheet || undefined, Math.max(0, preview.offset - 15))}>Previous</button>
              <span>Rows {preview.offset + (preview.rows.length ? 1 : 0)}–{preview.offset + preview.rows.length}</span>
              <button className="button-secondary" disabled={!preview.has_more} onClick={() => handlePreview(preview.datasetId, preview.selected_sheet || undefined, preview.offset + 15)}>Next</button>
              <button className="button-secondary" onClick={() => { previewRequest.current?.abort(); setPreview(null); }}>Close</button>
            </div>
          </div>
          <div className="table-frame">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 text-slate-600">
                <tr>
                  {preview.columns.map((col) => (
                    <th key={col} className="px-3 py-2 font-mono">{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200">
                {preview.rows.map((row, idx) => (
                  <tr key={idx}>
                    {preview.columns.map((col) => (
                      <td key={col} className="px-3 py-2 text-slate-700 font-mono whitespace-nowrap">
                        {row[col] === null ? 'NULL' : String(row[col])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
      {deleteCandidate && <RemoveDatasetDialog dataset={deleteCandidate} onClose={() => setDeleteCandidate(null)} onRemoved={handleRemoved} />}
    </div>
  );
};
