import React, { useEffect, useState } from 'react';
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
        onProgress(Math.round((e.loaded / e.total) * 100));
      }
    };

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
        reject(new Error(parsed?.detail || xhr.statusText || 'Upload failed'));
      }
    };
    xhr.onerror = () => reject(new Error('Network error during file upload.'));
    xhr.send(formData);
  });
}

export const DatasetsPage: React.FC = () => {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Dataset Upload state
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [confirmOverwrite, setConfirmOverwrite] = useState(false);
  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadPct, setUploadPct] = useState(0);

  // Trained Model (.joblib) Upload state
  const [modelFile, setModelFile] = useState<File | null>(null);
  const [modelDragActive, setModelDragActive] = useState(false);
  const [modelUploading, setModelUploading] = useState(false);

  // Preprocessing config state
  const [missingStrategy, setMissingStrategy] = useState('causal_ffill');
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
  } | null>(null);
  const [inspectingId, setInspectingId] = useState<number | null>(null);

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
      form.append('confirm_overwrite', String(confirmOverwrite));
      selectedFiles.forEach((f) => form.append('files', f));

      const created = await uploadWithProgress('/api/v1/datasets/upload', form, setUploadPct);
      setName('');
      setDescription('');
      setSelectedFiles([]);
      setConfirmOverwrite(false);
      setNotice(
        `Uploaded "${created.name}" (${created.source_format.toUpperCase()}, ${created.row_count.toLocaleString()} rows, ${created.column_count} columns).`
      );
      await loadDatasets();
    } catch (err: any) {
      setError(err.message || 'Dataset upload failed.');
    } finally {
      setUploading(false);
      setUploadPct(0);
    }
  };

  const handleUploadModel = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!modelFile) {
      setError('Select a trained .joblib model bundle first.');
      return;
    }
    setModelUploading(true);
    setError('');
    setNotice('');
    try {
      const form = new FormData();
      form.append('file', modelFile);
      const res = await apiRequest<any>('/models/import?activate=true', { method: 'POST', body: form });
      setModelFile(null);
      setNotice(`Imported and activated trained model: ${res.name}`);
    } catch (err: any) {
      setError(err.message || 'Model import failed.');
    } finally {
      setModelUploading(false);
    }
  };

  const handleLoadSample = async () => {
    setError('');
    setNotice('');
    try {
      const ds = await apiRequest<Dataset>('/datasets/load-sample', { method: 'POST' });
      setNotice(`Loaded sample dataset "${ds.name}".`);
      await loadDatasets();
    } catch (err: any) {
      setError(err.message || 'Failed to load sample dataset.');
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

  const handlePreview = async (datasetId: number, sheet?: string) => {
    setError('');
    try {
      const q = sheet ? `&sheet=${encodeURIComponent(sheet)}` : '';
      const res = await apiRequest<any>(`/datasets/${datasetId}/preview?limit=15${q}`);
      setPreview({
        datasetId,
        selected_sheet: res.selected_sheet,
        sheet_names: res.sheet_names || [],
        columns: res.columns,
        rows: res.rows,
      });
    } catch (err: any) {
      setError(err.message || 'Failed to preview dataset.');
    }
  };

  const handleDelete = async (datasetId: number) => {
    try {
      await apiRequest(`/datasets/${datasetId}`, { method: 'DELETE' });
      if (preview?.datasetId === datasetId) setPreview(null);
      if (inspectingId === datasetId) setInspectingId(null);
      await loadDatasets();
    } catch (err: any) {
      setError(err.message || 'Failed to delete dataset.');
    }
  };

  const inspectedDataset = datasets.find((d) => d.id === inspectingId) || null;
  const missingChartData = (inspectedDataset?.inspection_summary_json?.column_profiles || [])
    .slice()
    .sort((a, b) => b.missing_pct - a.missing_pct)
    .slice(0, 12);

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold text-white">Dataset Management &amp; Ingestion</h1>
          <p className="text-sm text-slate-400 mt-0.5">
            Upload Backblaze ZIP archives, CSV files, or Excel workbooks directly—or import pre-trained `.joblib` models separately.
          </p>
        </div>
        <button
          onClick={handleLoadSample}
          className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-semibold text-cyan-300"
        >
          <Sparkles className="w-4 h-4" />
          <span>Load Backblaze-Schema Sample CSV</span>
        </button>
      </div>

      {error && <ErrorBanner message={error} />}
      {notice && (
        <div className="p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-sm">
          {notice}
        </div>
      )}

      {/* Two Separate Upload Sections: A. Upload Dataset vs B. Upload Trained Model */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* A. UPLOAD DATASET */}
        <form
          onSubmit={handleUploadDataset}
          className="xl:col-span-2 bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4"
        >
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h2 className="text-sm font-semibold text-white flex items-center gap-2">
              <FileArchive className="w-4 h-4 text-cyan-400" />
              <span>A. Upload Dataset</span>
            </h2>
            <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-cyan-500/15 text-cyan-300 border border-cyan-500/30 font-medium">
              Accepted: CSV, CSV.GZ, XLSX, XLS, ZIP (Backblaze Archives)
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
              dragActive ? 'border-cyan-400 bg-cyan-500/10' : 'border-slate-700 bg-[#0B1120]/70 hover:border-slate-600'
            }`}
          >
            <Upload className="w-7 h-7 text-cyan-400 mx-auto mb-2" />
            <p className="text-sm text-slate-200 font-medium">
              Drag &amp; drop Backblaze `.zip`, `.csv`, `.xlsx`, or `.xls` files here
            </p>
            <p className="text-xs text-slate-400 mt-1">
              ZIP archives with nested folders and multiple CSVs are extracted and combined automatically.
            </p>
            <label className="inline-block mt-3 px-4 py-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-cyan-300 cursor-pointer">
              Browse Dataset Files
              <input
                type="file"
                multiple
                accept=".csv,.gz,.xlsx,.xls,.zip"
                className="hidden"
                onChange={(e) => handleDatasetFilesChosen(e.target.files)}
              />
            </label>
            {selectedFiles.length > 0 && (
              <p className="mt-2 text-xs text-emerald-400 font-mono">
                Selected ({selectedFiles.length}): {selectedFiles.map((f) => f.name).join(', ')}
              </p>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              placeholder="Dataset Name (e.g., Backblaze Q4 2024)"
              className="px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
            <input
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description or source notes"
              className="px-3 py-2 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100"
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3">
            <label className="flex items-center gap-2 text-xs text-slate-300 cursor-pointer">
              <input
                type="checkbox"
                checked={confirmOverwrite}
                onChange={(e) => setConfirmOverwrite(e.target.checked)}
                className="rounded border-slate-700 bg-[#0B1120] text-cyan-500"
              />
              Allow overwriting an existing dataset with the same name
            </label>

            <button
              type="submit"
              disabled={uploading}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white text-xs font-semibold"
            >
              <Upload className="w-4 h-4" />
              <span>{uploading ? `Uploading ${uploadPct}%...` : 'Upload & Inspect Dataset'}</span>
            </button>
          </div>

          {uploading && (
            <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden">
              <div className="h-full bg-cyan-500 transition-all" style={{ width: `${uploadPct}%` }} />
            </div>
          )}
        </form>

        {/* B. UPLOAD TRAINED MODEL */}
        <form
          onSubmit={handleUploadModel}
          className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col justify-between space-y-4"
        >
          <div className="space-y-3">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold text-white flex items-center gap-2">
                <Cpu className="w-4 h-4 text-indigo-400" />
                <span>B. Upload Trained Model</span>
              </h2>
              <span className="text-[11px] px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 font-medium">
                JOBLIB Only
              </span>
            </div>
            <p className="text-xs text-slate-400">
              Import a previously trained SentryAI or Google Colab `.joblib` model bundle without overwriting your datasets.
            </p>

            <div
              onDragOver={(e) => {
                e.preventDefault();
                setModelDragActive(true);
              }}
              onDragLeave={() => setModelDragActive(false)}
              onDrop={(e) => {
                e.preventDefault();
                setModelDragActive(false);
                if (e.dataTransfer.files?.[0]) setModelFile(e.dataTransfer.files[0]);
              }}
              className={`border-2 border-dashed rounded-xl p-5 text-center transition-colors ${
                modelDragActive ? 'border-indigo-400 bg-indigo-500/10' : 'border-slate-700 bg-[#0B1120]/70'
              }`}
            >
              <Cpu className="w-6 h-6 text-indigo-400 mx-auto mb-2" />
              <label className="inline-block px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-indigo-300 cursor-pointer">
                Select .joblib Model
                <input
                  type="file"
                  accept=".joblib"
                  className="hidden"
                  onChange={(e) => e.target.files?.[0] && setModelFile(e.target.files[0])}
                />
              </label>
              {modelFile && <p className="mt-2 text-xs text-emerald-400 font-mono truncate">{modelFile.name}</p>}
            </div>
          </div>

          <button
            type="submit"
            disabled={!modelFile || modelUploading}
            className="w-full py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-xs font-semibold"
          >
            {modelUploading ? 'Importing Model...' : 'Import & Activate Model'}
          </button>
        </form>
      </div>

      {/* Preprocessing Strategy & Memory Bar */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4 text-xs">
        <div className="flex flex-wrap items-center gap-3">
          <span className="font-semibold text-slate-200">Streaming Preprocessing:</span>
          <select
            value={missingStrategy}
            onChange={(e) => setMissingStrategy(e.target.value)}
            className="px-3 py-1.5 bg-[#0B1120] border border-slate-700 rounded-lg text-slate-200"
          >
            <option value="causal_ffill">Causal Per-Drive Forward-Fill (Recommended)</option>
            <option value="median">Train-Split Median Imputation</option>
            <option value="zero">Zero Imputation</option>
            <option value="drop_rows">Drop Rows with Missing Features</option>
          </select>
          <select
            value={chunkSize}
            onChange={(e) => setChunkSize(Number(e.target.value))}
            className="px-3 py-1.5 bg-[#0B1120] border border-slate-700 rounded-lg text-slate-200"
          >
            <option value={50000}>50,000 rows / chunk (Low RAM)</option>
            <option value={100000}>100,000 rows / chunk (Default)</option>
            <option value={150000}>150,000 rows / chunk</option>
            <option value={250000}>250,000 rows / chunk (High RAM)</option>
          </select>
          <label className="flex items-center gap-2 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={dropDuplicates}
              onChange={(e) => setDropDuplicates(e.target.checked)}
              className="rounded border-slate-700 bg-[#0B1120] text-cyan-500"
            />
            Deduplicate (serial_number, date)
          </label>
        </div>
        {systemMem && (
          <div className="text-slate-300 font-mono">
            RAM: <span className="text-emerald-400">{systemMem.available_ram_gb} GB avail</span> / {systemMem.total_ram_gb} GB
          </div>
        )}
      </div>

      {/* Dataset Dashboard List */}
      {loading ? (
        <LoadingState message="Loading datasets..." />
      ) : datasets.length === 0 ? (
        <EmptyState
          title="No Datasets Uploaded"
          description="Upload a Backblaze ZIP, CSV, XLSX, or XLS file above, or click 'Load Backblaze-Schema Sample CSV'."
        />
      ) : (
        <div className="space-y-4">
          {datasets.map((ds) => {
            const run = ds.latest_processing_run;
            const insp = ds.inspection_summary_json || {};
            return (
              <div key={ds.id} className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-4">
                <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
                  <div>
                    <div className="flex items-center gap-2.5 flex-wrap">
                      <Database className="w-4 h-4 text-cyan-400" />
                      <h3 className="text-base font-semibold text-white">{ds.name}</h3>
                      <span className="px-2 py-0.5 rounded bg-slate-800 text-cyan-300 text-[11px] font-mono uppercase">
                        {ds.source_format}
                      </span>
                      <span
                        className={`px-2.5 py-0.5 rounded-full text-xs font-semibold uppercase ${
                          ds.status === 'preprocessed'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : ds.status === 'preprocessing'
                            ? 'bg-cyan-500/15 text-cyan-300'
                            : ds.status === 'failed'
                            ? 'bg-rose-500/15 text-rose-400'
                            : 'bg-slate-800 text-slate-300'
                        }`}
                      >
                        {ds.status}
                      </span>
                      {insp.backblaze_detected && (
                        <span className="px-2 py-0.5 rounded bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-[11px]">
                          Backblaze SMART Detected ({insp.smart_columns_count} SMART cols)
                        </span>
                      )}
                    </div>
                    <p className="text-xs text-slate-400 mt-1">
                      Source: <span className="font-mono text-slate-300">{ds.filenames_json.join(', ')}</span> • Uploaded {new Date(ds.created_at).toLocaleString()} • {(ds.file_size_bytes / (1024 * 1024)).toFixed(2)} MB
                      {ds.extracted_csv_count > 0 ? ` • ${ds.extracted_csv_count} CSV(s) extracted from ZIP` : ''}
                    </p>
                    {ds.source_format === 'zip' && insp.extracted_filenames && insp.extracted_filenames.length > 0 && (
                      <div className="mt-2 text-[11px] text-slate-400 flex flex-wrap items-center gap-1.5">
                        <span className="text-cyan-300 font-medium">Extracted CSVs:</span>
                        {insp.extracted_filenames.slice(0, 8).map((fn) => (
                          <span key={fn} className="px-1.5 py-0.5 rounded bg-[#0B1120] border border-slate-800 font-mono text-slate-300">
                            {fn}
                          </span>
                        ))}
                        {insp.extracted_filenames.length > 8 && (
                          <span className="text-slate-500">+{insp.extracted_filenames.length - 8} more</span>
                        )}
                        {insp.schema_compatibility?.strategy && (
                          <span className="ml-1 px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                            Schema: {insp.schema_compatibility.strategy}
                          </span>
                        )}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {ds.sheet_names_json?.length > 1 && (
                      <div className="flex items-center gap-1.5 text-xs">
                        <FileSpreadsheet className="w-3.5 h-3.5 text-emerald-400" />
                        <select
                          value={ds.selected_sheet || ds.sheet_names_json[0]}
                          onChange={(e) => handleSelectSheet(ds.id, e.target.value)}
                          className="px-2 py-1 bg-[#0B1120] border border-slate-700 rounded text-xs text-slate-200"
                        >
                          {ds.sheet_names_json.map((sh) => (
                            <option key={sh} value={sh}>{sh}</option>
                          ))}
                        </select>
                      </div>
                    )}
                    <button
                      onClick={() => setInspectingId(inspectingId === ds.id ? null : ds.id)}
                      className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200"
                    >
                      {inspectingId === ds.id ? 'Hide Health' : 'Column Health'}
                    </button>
                    <button
                      onClick={() => handlePreview(ds.id, ds.selected_sheet || undefined)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-slate-200"
                    >
                      <Eye className="w-3.5 h-3.5" />
                      <span>Preview</span>
                    </button>
                    <button
                      disabled={ds.status === 'preprocessing'}
                      onClick={() => handlePreprocess(ds.id)}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-xs font-semibold text-white"
                    >
                      <Play className="w-3.5 h-3.5" />
                      <span>{ds.status === 'preprocessing' ? 'Processing...' : 'Preprocess'}</span>
                    </button>
                    {ds.status === 'preprocessed' && (
                      <Link
                        to="/training"
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-xs font-semibold text-white"
                      >
                        <Cpu className="w-3.5 h-3.5" />
                        <span>Train Model</span>
                      </Link>
                    )}
                    <button
                      onClick={() => handleDelete(ds.id)}
                      className="p-1.5 rounded-lg bg-slate-800 hover:bg-rose-500/20 text-slate-400 hover:text-rose-400"
                      title="Delete dataset"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  </div>
                </div>

                {/* Dataset Health Summary Grid */}
                <div className="grid grid-cols-2 sm:grid-cols-4 lg:grid-cols-8 gap-3 bg-[#0B1120] border border-slate-800 rounded-lg p-3 text-xs">
                  <div><p className="text-slate-400">Rows</p><p className="font-bold text-white">{(insp.row_count ?? ds.row_count).toLocaleString()}</p></div>
                  <div><p className="text-slate-400">Columns</p><p className="font-bold text-white">{insp.column_count ?? ds.column_count}</p></div>
                  <div><p className="text-slate-400">Missing Cells</p><p className="font-bold text-amber-300">{(insp.missing_values_count ?? 0).toLocaleString()}</p></div>
                  <div><p className="text-slate-400">Duplicates</p><p className="font-bold text-white">{(insp.duplicate_rows_count ?? 0).toLocaleString()}</p></div>
                  <div><p className="text-slate-400">Infinite Vals</p><p className="font-bold text-white">{insp.infinite_values_count ?? 0}</p></div>
                  <div><p className="text-slate-400">Failed Drives</p><p className="font-bold text-rose-400">{insp.failed_drives_count ?? 0}</p></div>
                  <div><p className="text-slate-400">Healthy Drives</p><p className="font-bold text-emerald-400">{insp.healthy_drives_count ?? 0}</p></div>
                  <div><p className="text-slate-400">Target Col</p><p className="font-mono font-bold text-cyan-300">{insp.target_column || 'N/A'}</p></div>
                </div>

                {insp && (insp as any).memory_profile?.memory_warning && (
                  <div className="text-xs bg-amber-500/10 border border-amber-500/30 text-amber-200 rounded-lg px-3 py-2">
                    {(insp as any).memory_profile.memory_warning}
                  </div>
                )}

                {run && run.status === 'running' && (
                  <div className="space-y-1">
                    <div className="flex justify-between text-xs text-cyan-300">
                      <span>{run.current_stage}</span>
                      <span>{run.progress_pct}%</span>
                    </div>
                    <div className="w-full h-2 bg-slate-800 rounded-full overflow-hidden">
                      <div className="h-full bg-cyan-500 transition-all" style={{ width: `${run.progress_pct}%` }} />
                    </div>
                  </div>
                )}

                {run && run.status === 'completed' && (
                  <div className="flex flex-wrap items-center gap-4 text-xs text-emerald-400 bg-emerald-500/5 border border-emerald-500/20 rounded-lg px-3 py-2">
                    <CheckCircle2 className="w-4 h-4 shrink-0" />
                    <span>
                      Preprocessed: {run.final_training_rows.toLocaleString()} training rows • {run.selected_features_json.length} selected features •{' '}
                      {run.removed_features_json.length} excluded/dropped columns
                    </span>
                  </div>
                )}

                {ds.error_message && <ErrorBanner message={ds.error_message} />}
              </div>
            );
          })}
        </div>
      )}

      {/* Column Health & Missing-Value Visualization */}
      {inspectedDataset && (
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-white">
              Column Inspection &amp; Missing Values ({inspectedDataset.name})
            </h3>
            <button onClick={() => setInspectingId(null)} className="text-xs text-slate-400 hover:text-white">Close</button>
          </div>

          {missingChartData.length > 0 && (
            <div className="h-56">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={missingChartData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1E293B" />
                  <XAxis dataKey="name" stroke="#94A3B8" tick={{ fontSize: 10 }} />
                  <YAxis stroke="#94A3B8" tick={{ fontSize: 11 }} unit="%" />
                  <Tooltip contentStyle={{ backgroundColor: '#0B1120', borderColor: '#1E293B', color: '#F8FAFC' }} />
                  <Bar dataKey="missing_pct" name="Missing %" fill="#f59e0b" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}

          <div className="max-h-64 overflow-y-auto overflow-x-auto border border-slate-800 rounded-lg">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#0B1120] text-slate-400 sticky top-0">
                <tr>
                  <th className="px-3 py-2">Column</th>
                  <th className="px-3 py-2">Role</th>
                  <th className="px-3 py-2">Dtype</th>
                  <th className="px-3 py-2">Missing</th>
                  <th className="px-3 py-2">Missing %</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {(inspectedDataset.inspection_summary_json?.column_profiles || []).map((col) => (
                  <tr key={col.name}>
                    <td className="px-3 py-1.5 font-mono text-cyan-300">{col.name}</td>
                    <td className="px-3 py-1.5 uppercase text-slate-300">{col.role}</td>
                    <td className="px-3 py-1.5 font-mono text-slate-400">{col.dtype}</td>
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
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-3">
          <div className="flex items-center justify-between flex-wrap gap-2">
            <h3 className="text-sm font-semibold text-white">
              Dataset Preview {preview.selected_sheet ? `(Sheet: ${preview.selected_sheet})` : '(First 15 Rows)'}
            </h3>
            <button onClick={() => setPreview(null)} className="text-xs text-slate-400 hover:text-white">Close</button>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-[#0B1120] text-slate-400">
                <tr>
                  {preview.columns.slice(0, 14).map((col) => (
                    <th key={col} className="px-3 py-2 font-mono">{col}</th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800">
                {preview.rows.map((row, idx) => (
                  <tr key={idx}>
                    {preview.columns.slice(0, 14).map((col) => (
                      <td key={col} className="px-3 py-2 text-slate-300 font-mono whitespace-nowrap">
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
    </div>
  );
};
