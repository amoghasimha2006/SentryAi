import { useEffect, useRef, useState, type ReactNode } from 'react';
import { NavLink } from 'react-router-dom';
import { useResultScope } from '../context/ResultScope';
import type { Dataset, User } from '../types';
import '../styles/overview/fonts.css';
import '../styles/overview/overview.css';

const BUILD_LINKS = [
  { to: '/datasets', label: 'Datasets' },
  { to: '/training', label: 'Training' },
  { to: '/performance', label: 'Model performance' },
];
const MONITOR_LINKS = [
  { to: '/monitoring', label: 'Drives' },
  { to: '/predictions', label: 'Predictions' },
  { to: '/alerts', label: 'Alerts' },
  { to: '/recommendations', label: 'Maintenance' },
];
const ACCOUNT_LINKS = [
  { to: '/profile', label: 'Profile' },
  { to: '/settings', label: 'Settings' },
  { to: '/about', label: 'About' },
];

const API_LABELS = { checking: 'Checking API', connected: 'API connected', offline: 'API offline' };

type Menu = 'monitor' | 'account';

/** Frosted chrome for the Overview route only. Every other route uses the sidebar in Layout. */
export function OverviewShell({ health, user, onLogout, onRemoveDataset, children }: {
  health: keyof typeof API_LABELS;
  user: User | null;
  onLogout: () => void;
  onRemoveDataset: (dataset: Dataset) => void;
  children: ReactNode;
}) {
  const scope = useResultScope();
  const { dataset, selection, run } = scope;
  const [menu, setMenu] = useState<Menu | null>(null);
  const [scrolled, setScrolled] = useState(false);
  const header = useRef<HTMLElement>(null);

  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 12);
    onScroll();
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);

  useEffect(() => {
    if (!menu) return;
    const toggle = () => header.current?.querySelector<HTMLButtonElement>(`[data-menu="${menu}"]`);
    const onPointerDown = (event: PointerEvent) => {
      if (!toggle()?.parentElement?.contains(event.target as Node)) setMenu(null);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      toggle()?.focus();
      setMenu(null);
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [menu]);

  const menuProps = (name: Menu) => ({
    type: 'button' as const,
    'data-menu': name,
    'aria-expanded': menu === name,
    'aria-controls': `so-${name}`,
    onClick: () => setMenu(current => current === name ? null : name),
  });

  return (
    <div className="sentry-overview-shell">
      <a href="#workspace-content" className="so-skip">Skip to content</a>

      <header ref={header} className={scrolled ? 'so-top is-scrolled' : 'so-top'}>
        <div className="so-brand">
          <svg width="20" height="20" viewBox="0 0 20 20" fill="none" stroke="#fff" strokeWidth="1.4" aria-hidden="true"><path d="M10 1.5l7 3v5c0 4.4-3 7.6-7 9-4-1.4-7-4.6-7-9v-5z" /><circle cx="10" cy="9.5" r="2.6" /></svg>
          <b>SentryAI</b><span>— HDD failure risk</span>
        </div>

        <nav className="so-island so-glass" aria-label="Main navigation">
          <NavLink to="/" end className="so-nav" onClick={() => window.scrollTo({ top: 0 })}>Overview</NavLink>
          <div className="so-build" role="group" aria-label="Build a model">
            <span className="so-build-label">Build a model</span>
            {BUILD_LINKS.map((link, index) => (
              <span key={link.to} style={{ display: 'contents' }}>
                {index > 0 && <i aria-hidden="true">›</i>}
                <NavLink to={link.to} className="so-nav">{link.label}</NavLink>
              </span>
            ))}
          </div>
          <div className="so-menu-wrap">
            <button className="so-nav" {...menuProps('monitor')}>Monitor <span aria-hidden="true">▾</span></button>
            <div className="so-menu so-glass" id="so-monitor" style={{ position: 'absolute' }} hidden={menu !== 'monitor'}>
              {MONITOR_LINKS.map(link => <NavLink key={link.to} to={link.to}>{link.label}</NavLink>)}
            </div>
          </div>
        </nav>

        <div className="so-top-right">
          <div className="so-api" role="status" data-health={health}><span className="so-dot" aria-hidden="true" /><span>{API_LABELS[health]}</span></div>
          <div className="so-menu-wrap">
            <button className="so-circle" aria-label="Account menu" {...menuProps('account')}>
              <svg width="16" height="16" viewBox="0 0 16 16" fill="#fff" aria-hidden="true">
                {[3, 8, 13].flatMap(y => [3, 8, 13].map(x => <circle key={`${x}-${y}`} cx={x} cy={y} r="1.3" />))}
              </svg>
            </button>
            <div className="so-menu so-glass" id="so-account" style={{ position: 'absolute' }} hidden={menu !== 'account'}>
              <div className="so-menu-head">{user?.full_name}<small>Signed in</small></div>
              {ACCOUNT_LINKS.map(link => <NavLink key={link.to} to={link.to}>{link.label}</NavLink>)}
              <button type="button" onClick={onLogout}>Sign out</button>
            </div>
          </div>
        </div>
      </header>

      {dataset && (
        <>
          <section className="so-context so-glass" aria-label="Result scope">
            <div className="so-field">
              <label htmlFor="so-dataset">Dataset</label>
              <select id="so-dataset" value={dataset.id} onChange={event => scope.selectDataset(Number(event.target.value))}>
                {scope.datasets.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
              </select>
            </div>
            <div className="so-field">
              <label htmlFor="so-run">Training run</label>
              <select id="so-run" value={selection.runId ?? ''} onChange={event => scope.selectRun(dataset.id, Number(event.target.value) || undefined)}>
                <option value="">Follow latest run</option>
                {scope.runs.map(item => <option key={item.id} value={item.id}>#{item.id} · {item.status.replace(/_/g, ' ')}</option>)}
              </select>
            </div>
            <div className="so-field">
              <label htmlFor="so-model">Model</label>
              <select id="so-model" value={scope.modelId ?? ''} disabled={!run?.lgbm_model && !run?.rf_model}
                onChange={event => scope.selectModel(Number(event.target.value))}>
                {!run?.lgbm_model && !run?.rf_model && <option value="">No trained models yet</option>}
                {run?.lgbm_model && <option value={run.lgbm_model.id}>LightGBM</option>}
                {run?.rf_model && <option value={run.rf_model.id}>Random Forest</option>}
              </select>
            </div>
            <button type="button" className="so-circle" aria-label={`Remove dataset ${dataset.name}`}
              title="Remove selected dataset" onClick={() => onRemoveDataset(dataset)}>−</button>
          </section>
          {run?.error_message && <p className="so-context-note is-error">{run.error_message}</p>}
          {run && !run.error_message && ['queued', 'running'].includes(run.status) && <p className="so-context-note">Training {run.status}</p>}
          {!run && <p className="so-context-note">No training runs yet</p>}
        </>
      )}

      <main id="workspace-content">{children}</main>
    </div>
  );
}
