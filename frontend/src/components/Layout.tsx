import React, { Suspense, useEffect, useRef, useState } from 'react';
import { NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bell,
  Cpu,
  Database,
  HardDrive,
  Info,
  LayoutDashboard,
  LogOut,
  Menu,
  Minus,
  PanelLeftClose,
  PanelLeftOpen,
  Settings,
  ShieldAlert,
  Wrench,
  X,
} from 'lucide-react';
import { useAuth } from '../context/AuthContext';
import { EmptyState, ErrorBanner, LoadingState } from './StateViews';
import { useResultScope } from '../context/ResultScope';
import { RemoveDatasetDialog } from './RemoveDatasetDialog';
import { OverviewShell } from './OverviewShell';
import type { Dataset } from '../types';

const NAV_GROUPS = [
  { title: 'Monitor', items: [
    { to: '/', label: 'Overview', icon: LayoutDashboard, end: true },
    { to: '/monitoring', label: 'Drives', icon: HardDrive },
    { to: '/predictions', label: 'Predictions', icon: Activity },
    { to: '/alerts', label: 'Alerts', icon: Bell },
    { to: '/recommendations', label: 'Maintenance', icon: Wrench },
  ] },
  { title: 'Build a model', items: [
    { to: '/datasets', label: 'Datasets', icon: Database },
    { to: '/training', label: 'Training', icon: Cpu },
    { to: '/performance', label: 'Model performance', icon: BarChart3 },
  ] },
  { title: 'Project', items: [
    { to: '/settings', label: 'Settings', icon: Settings },
    { to: '/about', label: 'About', icon: Info },
  ] },
];

export const Layout: React.FC = () => {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const scope = useResultScope();
  const { dataset, selection, run } = scope;
  const scoped = !['/datasets', '/settings', '/about', '/profile'].includes(pathname);
  const trainingPage = pathname === '/training';
  const outletKey = trainingPage ? `training-${selection.datasetId}`
    : scoped ? `${pathname}-${selection.datasetId}-${run?.id}-${run?.status}-${scope.modelId}` : pathname;
  const models = [run?.lgbm_model, run?.rf_model].filter(model => model != null);
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [sidebarPreview, setSidebarPreview] = useState(false);
  const sidebarToggle = useRef<HTMLButtonElement>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [deleteCandidate, setDeleteCandidate] = useState<Dataset | null>(null);
  const [health, setHealth] = useState<'checking' | 'connected' | 'offline'>('checking');

  useEffect(() => {
    let stopped = false;
    let pending: AbortController | undefined;
    const check = async () => {
      pending = new AbortController();
      const request = pending;
      const timeout = window.setTimeout(() => request.abort(), 5000);
      try {
        const response = await fetch('/health', { signal: request.signal, cache: 'no-store' });
        const payload = response.ok ? await response.json() : null;
        if (!stopped) setHealth(payload?.status === 'healthy' ? 'connected' : 'offline');
      } catch {
        if (!stopped) setHealth('offline');
      } finally {
        window.clearTimeout(timeout);
      }
    };
    void check();
    const interval = window.setInterval(check, 20000);
    return () => {
      stopped = true;
      pending?.abort();
      window.clearInterval(interval);
    };
  }, []);

  useEffect(() => {
    if (!mobileOpen && !sidebarPreview) return;
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setMobileOpen(false);
      setSidebarPreview(false);
      if (sidebarPreview && document.activeElement?.closest('#desktop-navigation')) sidebarToggle.current?.focus();
    };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [mobileOpen, sidebarPreview]);

  const currentPage = NAV_GROUPS.flatMap(group => group.items).find(item => item.to === pathname)?.label
    ?? (pathname.startsWith('/drives/') ? 'Drive details' : 'Profile');

  const handleLogout = () => {
    logout();
    navigate('/login');
  };

  const sidebarContent = (
    <div className="sidebar">
      <div className="sidebar-brand flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-5">
        <NavLink to="/" onClick={() => setMobileOpen(false)} className="flex items-center gap-2.5 min-w-0">
          <span className="brand-mark"><ShieldAlert className="size-5" aria-hidden="true" /></span>
          <span className="min-w-0"><strong className="block text-base tracking-tight">SentryAI</strong><small className="block text-[11px] text-slate-600">HDD failure risk</small></span>
        </NavLink>
        <button type="button" onClick={() => setMobileOpen(false)} className="button-secondary lg:hidden" aria-label="Close navigation">
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>

      <nav aria-label="Main navigation" className="flex-1 space-y-4 overflow-y-auto px-3 py-4">
        {NAV_GROUPS.map(group => (
          <div key={group.title} className="space-y-1">
            <p className="px-2 pb-1 text-[11px] font-semibold text-slate-600">{group.title}</p>
            {group.items.map(({ icon: Icon, to, label, end }) => (
              <NavLink key={to} to={to} end={end} onClick={() => setMobileOpen(false)}
                className={({ isActive }) => isActive ? 'nav-item active' : 'nav-item'}>
                <Icon className="size-4 shrink-0" aria-hidden="true" /><span>{label}</span>
              </NavLink>
            ))}
          </div>
        ))}
      </nav>
      <div className="border-t border-slate-200 px-3 py-3">
        <NavLink to="/profile" onClick={() => setMobileOpen(false)} className="nav-item">
          <span className="grid size-7 shrink-0 place-items-center rounded-full bg-indigo-100 text-xs font-bold text-indigo-800" aria-hidden="true">{user?.full_name?.slice(0, 1)}</span>
          <span className="min-w-0"><span className="block truncate text-slate-900">{user?.full_name}</span><span className="block truncate text-[11px]">Profile</span></span>
        </NavLink>
        <button type="button" onClick={handleLogout} className="nav-item mt-1 w-full text-left"><LogOut className="size-4" aria-hidden="true" /> Sign out</button>
      </div>
    </div>
  );

  const page = scoped && !dataset ? (scope.loading
      ? <LoadingState message="Loading datasets…" />
      : <EmptyState title="No dataset selected" description="Load a sample or upload telemetry on the Datasets page." action={<NavLink className="button-primary" to="/datasets">Open datasets</NavLink>} />
    ) : <Suspense key={outletKey} fallback={<LoadingState message="Loading page…" />}><Outlet /></Suspense>;
  const removeDialog = deleteCandidate && <RemoveDatasetDialog dataset={deleteCandidate} onClose={() => setDeleteCandidate(null)} onRemoved={scope.refresh} />;

  if (pathname === '/') {
    return (
      <OverviewShell health={health} user={user} onLogout={handleLogout} onRemoveDataset={setDeleteCandidate}>
        {scope.error && <div className="so-state"><ErrorBanner message={scope.error} /></div>}
        {page}
        {removeDialog}
      </OverviewShell>
    );
  }

  return (
    <div className="workspace flex">
      <a href="#workspace-content" className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-3 focus:z-[60] focus:bg-white focus:p-2">Skip to content</a>
      <div className="desktop-nav-dock hidden lg:block" data-pinned={sidebarOpen}
        onPointerEnter={event => {
          if (!sidebarOpen && event.pointerType === 'mouse') setSidebarPreview(true);
        }}
        onPointerLeave={event => {
          if (!event.currentTarget.ownerDocument.activeElement?.closest('#desktop-navigation')) setSidebarPreview(false);
        }}>
        <button ref={sidebarToggle} type="button" className="desktop-nav-toggle button-secondary"
          onClick={() => {
            setSidebarOpen(open => !open);
            setSidebarPreview(false);
          }}
          aria-label={sidebarOpen ? 'Hide sidebar' : 'Show sidebar'}
          title={sidebarOpen ? 'Hide sidebar' : 'Keep sidebar open'}
          aria-expanded={sidebarOpen || sidebarPreview} aria-controls="desktop-navigation">
          {sidebarOpen ? <PanelLeftClose className="size-4" aria-hidden="true" /> : <PanelLeftOpen className="size-4" aria-hidden="true" />}
        </button>
        <aside id="desktop-navigation" className="desktop-nav-panel" data-open={sidebarOpen || sidebarPreview}
          onBlur={event => {
            if (!event.currentTarget.contains(event.relatedTarget) && !event.currentTarget.parentElement?.matches(':hover')) setSidebarPreview(false);
          }}>
          {sidebarContent}
        </aside>
      </div>
      {mobileOpen && (
        <div className="fixed inset-0 z-50 flex lg:hidden" id="mobile-navigation">
          <div className="h-full w-[min(80vw,260px)]">{sidebarContent}</div>
          <button type="button" aria-label="Dismiss navigation" className="flex-1 bg-slate-900/30" onClick={() => setMobileOpen(false)} />
        </div>
      )}
      <div className="min-w-0 flex-1">
        <header className="topbar">
          <div className="topbar-inner">
            <div className="flex items-center gap-2.5">
              <button type="button" onClick={() => setMobileOpen(true)} className="button-secondary lg:hidden"
                aria-label="Open menu" aria-expanded={mobileOpen} aria-controls={mobileOpen ? 'mobile-navigation' : undefined}>
                <Menu className="size-4" aria-hidden="true" />
              </button>
              <span className="text-sm font-semibold">{currentPage}</span>
            </div>
            <div role="status" className="api-status">
              <span className={'size-2 rounded-full ' + (health === 'connected' ? 'bg-emerald-600' : health === 'offline' ? 'bg-rose-600' : 'bg-slate-400')} aria-hidden="true" />
              {health === 'connected' ? 'API connected' : health === 'offline' ? 'API offline' : 'Checking API'}
            </div>
          </div>
        </header>

        <main id="workspace-content" className="workspace-main">
          {scoped && scope.error && <div className="mb-3"><ErrorBanner message={scope.error} /></div>}
          {scoped && dataset && (
            <section className="scope-strip" aria-label="Result scope">
              <div className="scope-dataset">
                <label>Dataset
                  <select className="select-control" value={dataset.id} onChange={event => scope.selectDataset(Number(event.target.value))}>
                    {scope.datasets.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
                  </select>
                </label>
                <button type="button" className="scope-remove-dataset" aria-label={`Remove dataset ${dataset.name}`}
                  title="Remove selected dataset" onClick={() => setDeleteCandidate(dataset)}>
                  <Minus className="size-4" aria-hidden="true" />
                </button>
              </div>
              <label>Training run
                <select className="select-control" value={selection.runId ?? ''} onChange={event => scope.selectRun(dataset.id, Number(event.target.value) || undefined)}>
                  <option value="">Follow latest run</option>
                  {scope.runs.map(item => <option key={item.id} value={item.id}>#{item.id} · {item.status.replace(/_/g, ' ')}</option>)}
                </select>
              </label>
              {models.length > 0 && <label>Model
                <select className="select-control" value={scope.modelId ?? ''} onChange={event => scope.selectModel(Number(event.target.value))}>
                  {run?.lgbm_model && <option value={run.lgbm_model.id}>LightGBM</option>}
                  {run?.rf_model && <option value={run.rf_model.id}>Random Forest</option>}
                </select>
              </label>}
              {run?.error_message && <p className="scope-note text-rose-800">{run.error_message}</p>}
              {run && !run.error_message && ['queued', 'running'].includes(run.status) && <p className="scope-note">Training {run.status}</p>}
              {!run && <p className="scope-note">No training runs yet</p>}
            </section>
          )}
          {page}
        </main>
        {removeDialog}
      </div>
    </div>
  );
};
