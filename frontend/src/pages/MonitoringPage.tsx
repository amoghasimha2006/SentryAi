import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowUpDown, ChevronLeft, ChevronRight, ExternalLink, Search } from 'lucide-react';
import { useScopedApi } from '../context/ResultScope';
import { DriveSummary } from '../types';
import { RiskBadge } from '../components/RiskBadge';
import { EmptyState, ErrorBanner, LoadingState } from '../components/StateViews';

function formatCapacity(bytes?: number | null): string {
  if (!bytes) return '—';
  const tb = bytes / 1e12;
  return `${tb.toFixed(1)} TB`;
}

export const MonitoringPage: React.FC = () => {
  const scopedRequest = useScopedApi();
  const [items, setItems] = useState<DriveSummary[]>([]);
  const [total, setTotal] = useState(0);
  const [modelsList, setModelsList] = useState<string[]>([]);
  const [search, setSearch] = useState('');
  const [riskFilter, setRiskFilter] = useState('');
  const [modelFilter, setModelFilter] = useState('');
  const [sortBy, setSortBy] = useState('risk_score');
  const [sortOrder, setSortOrder] = useState<'asc' | 'desc'>('desc');
  const [page, setPage] = useState(1);
  const pageSize = 15;
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    scopedRequest<string[]>('/drives/models-list').then(setModelsList).catch(() => {});
  }, []);

  useEffect(() => {
    setLoading(true);
    const params = new URLSearchParams({
      page: String(page),
      page_size: String(pageSize),
      sort_by: sortBy,
      sort_order: sortOrder,
    });
    if (search.trim()) params.set('search', search.trim());
    if (riskFilter) params.set('risk_category', riskFilter);
    if (modelFilter) params.set('model_filter', modelFilter);

    scopedRequest<{ items: DriveSummary[]; total: number }>(`/drives?${params.toString()}`)
      .then((res) => {
        setItems(res.items);
        setTotal(res.total);
        setError('');
      })
      .catch((err) => setError(err.message || 'Failed to load HDD monitoring records.'))
      .finally(() => setLoading(false));
  }, [page, search, riskFilter, modelFilter, sortBy, sortOrder]);

  const toggleSort = (col: string) => {
    if (sortBy === col) {
      setSortOrder((prev) => (prev === 'desc' ? 'asc' : 'desc'));
    } else {
      setSortBy(col);
      setSortOrder('desc');
    }
    setPage(1);
  };

  const totalPages = Math.max(1, Math.ceil(total / pageSize));

  return (
    <div className="page drives-page">
      <div>
        <h1>Drive inventory</h1>
        <p className="text-sm text-slate-600 mt-0.5">
          Search, filter, and inspect individual hard drives and their predicted failure risk scores.
        </p>
      </div>

      {/* Filters Bar */}
      <div className="drives-toolbar">
        <div className="relative md:col-span-2">
          <Search className="w-4 h-4 text-slate-600 absolute left-3 top-3" />
          <input
            type="search"
            aria-label="Search drives"
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              setPage(1);
            }}
            placeholder="Search by serial number or drive model..."
            className="w-full pl-9 pr-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900 focus:outline-none focus:border-blue-500"
          />
        </div>

        <select
          aria-label="Risk category"
          value={riskFilter}
          onChange={(e) => {
            setRiskFilter(e.target.value);
            setPage(1);
          }}
          className="select-control"
        >
          <option value="">All Risk Categories</option>
          <option value="HIGH">High Risk</option>
          <option value="MEDIUM">Medium Risk</option>
          <option value="LOW">Low Risk</option>
        </select>

        <select
          aria-label="Drive model"
          value={modelFilter}
          onChange={(e) => {
            setModelFilter(e.target.value);
            setPage(1);
          }}
          className="select-control"
        >
          <option value="">All Drive Models</option>
          {modelsList.map((m) => (
            <option key={m} value={m}>{m}</option>
          ))}
        </select>
      </div>

      {error && <ErrorBanner message={error} />}

      {loading ? (
        <LoadingState message="Loading drive inventory..." />
      ) : items.length === 0 ? (
        <EmptyState
          title="No Matching Drives Found"
          description="Upload and preprocess a Backblaze dataset, or adjust your search and risk filters."
        />
      ) : (
        <div className="surface overflow-hidden">
          <div className="table-frame inventory-table">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200">
                <tr>
                  <th scope="col" className="px-4 py-3" aria-sort={sortBy === 'serial_number' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined}>
                    <button type="button" className="inline-flex items-center gap-1" onClick={() => toggleSort('serial_number')}>Serial Number <ArrowUpDown className="w-3 h-3" /></button>
                  </th>
                  <th scope="col" className="px-4 py-3" aria-sort={sortBy === 'model' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined}>
                    <button type="button" className="inline-flex items-center gap-1" onClick={() => toggleSort('model')}>Model <ArrowUpDown className="w-3 h-3" /></button>
                  </th>
                  <th className="px-4 py-3">Capacity</th>
                  <th scope="col" className="px-4 py-3" aria-sort={sortBy === 'last_observed_date' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined}>
                    <button type="button" className="inline-flex items-center gap-1" onClick={() => toggleSort('last_observed_date')}>Last Observed <ArrowUpDown className="w-3 h-3" /></button>
                  </th>
                  <th className="px-4 py-3">Dataset Status</th>
                  <th scope="col" className="px-4 py-3" aria-sort={sortBy === 'risk_score' ? (sortOrder === 'asc' ? 'ascending' : 'descending') : undefined}>
                    <button type="button" className="inline-flex items-center gap-1" onClick={() => toggleSort('risk_score')}>Predicted Risk <ArrowUpDown className="w-3 h-3" /></button>
                  </th>
                  <th className="px-4 py-3 text-right">Details</th>
                </tr>
              </thead>
              <tbody >
                {items.map((drive) => (
                  <tr key={drive.id} >
                    <td className="px-4 py-3 font-mono text-xs text-blue-800 font-semibold">{drive.serial_number}</td>
                    <td className="px-4 py-3 text-slate-800">{drive.model}</td>
                    <td className="px-4 py-3 text-slate-600">{formatCapacity(drive.capacity_bytes)}</td>
                    <td className="px-4 py-3 text-slate-600">{drive.last_observed_date || '—'}</td>
                    <td className="px-4 py-3">
                      {drive.observed_failure ? (
                        <span className="px-2 py-0.5 rounded text-xs font-medium bg-rose-500/15 text-rose-800 border border-rose-500/30">
                          Failure Recorded
                        </span>
                      ) : (
                        <span className="px-2 py-0.5 rounded text-xs font-medium bg-slate-100 text-slate-700">
                          Operational
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <RiskBadge category={drive.risk_category} score={drive.risk_score} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <Link
                        to={`/drives/${encodeURIComponent(drive.serial_number)}`}
                        className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-blue-50 text-xs font-medium text-blue-800"
                      >
                        <span>Inspect</span>
                        <ExternalLink className="w-3.5 h-3.5" />
                      </Link>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="px-4 py-3 border-t border-slate-200 flex items-center justify-between text-xs text-slate-600">
            <span>
              Showing {(page - 1) * pageSize + 1}–{Math.min(page * pageSize, total)} of {total} drives
            </span>
            <div className="flex items-center gap-2">
              <button
                aria-label="Previous page"
                disabled={page <= 1}
                onClick={() => setPage((p) => p - 1)}
                className="p-1.5 rounded bg-slate-100 hover:bg-blue-50 disabled:opacity-40"
              >
                <ChevronLeft className="w-4 h-4" />
              </button>
              <span>Page {page} of {totalPages}</span>
              <button
                aria-label="Next page"
                disabled={page >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="p-1.5 rounded bg-slate-100 hover:bg-blue-50 disabled:opacity-40"
              >
                <ChevronRight className="w-4 h-4" />
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
