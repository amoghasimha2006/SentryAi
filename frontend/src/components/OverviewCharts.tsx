import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { chartDate, smartLabel } from './Charts';

/** Lightweight charts for the frosted Overview. Other routes keep the Recharts components. */

const RISKS = [
  { key: 'LOW', label: 'Low', color: 'var(--so-risk-low)' },
  { key: 'MEDIUM', label: 'Medium', color: 'var(--so-risk-medium)' },
  { key: 'HIGH', label: 'High', color: 'var(--so-risk-high)' },
] as const;

const plural = (count: number, word: string) => `${count.toLocaleString()} ${word}${count === 1 ? '' : 's'}`;

export function OverviewCard({ span, title, description, action, children }: {
  span: 5 | 7 | 12;
  title: string;
  description?: string;
  action?: ReactNode;
  children: ReactNode;
}) {
  return (
    <article className={`so-card so-glass so-span-${span}`} aria-label={title}>
      <div className="so-card-head">
        <div><h2>{title}</h2>{description && <p>{description}</p>}</div>
        {action}
      </div>
      <div className="so-card-body">{children}</div>
    </article>
  );
}

export function OverviewEmpty({ title, text, link }: { title: string; text: string; link?: { to: string; label: string } }) {
  return (
    <div className="so-empty">
      <svg viewBox="0 0 32 32" fill="none" stroke="#fff" strokeWidth="1.4" aria-hidden="true"><path d="M5 27h22M8 23v-6M14 23v-11M20 23v-8M26 23V8" strokeDasharray="2 2.5" /></svg>
      <strong>{title}</strong>
      <p>{text}</p>
      {link && <Link to={link.to} className="so-pill so-pill-line">{link.label} →</Link>}
    </div>
  );
}

type Tip = { text: string; x: number; y: number } | null;

function useTooltip() {
  const [tip, setTip] = useState<Tip>(null);
  const box = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const hide = () => setTip(null);
    window.addEventListener('scroll', hide, { passive: true, capture: true });
    return () => window.removeEventListener('scroll', hide, { capture: true });
  }, []);

  useLayoutEffect(() => {
    if (!tip || !box.current) return;
    const width = box.current.offsetWidth;
    box.current.style.left = `${Math.min(Math.max(8, tip.x - width / 2), window.innerWidth - width - 8)}px`;
  }, [tip]);

  const tipProps = (text: string) => ({
    onPointerMove: (event: React.PointerEvent) => setTip({ text, x: event.clientX, y: event.clientY }),
    onPointerLeave: () => setTip(null),
    onFocus: (event: React.FocusEvent) => {
      const rect = event.currentTarget.getBoundingClientRect();
      setTip({ text, x: rect.left + rect.width / 2, y: rect.top + 40 });
    },
    onBlur: () => setTip(null),
  });

  const tooltip = tip && <div ref={box} className="so-tip" aria-hidden="true" style={{ top: Math.max(8, tip.y - 40) }}>{tip.text}</div>;
  return { tipProps, tooltip };
}

export function FailureChart({ data }: { data: { date: string; failures: number }[] }) {
  const [asTable, setAsTable] = useState(false);
  const [active, setActive] = useState(0);
  const { tipProps, tooltip } = useTooltip();
  if (!data.length) return <OverviewEmpty title="No failure history" text="No historical failure observations for this dataset." />;

  const max = Math.max(2, Math.ceil(Math.max(...data.map(item => item.failures)) / 2) * 2);
  const ticks = data.length === 1 ? [0] : [...new Set([0, Math.floor((data.length - 1) / 2), data.length - 1])];

  // One tab stop for the whole chart; arrow keys move between days.
  const move = (event: React.KeyboardEvent<HTMLDivElement>) => {
    const step = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
    if (!step) return;
    event.preventDefault();
    const next = Math.min(Math.max(active + step, 0), data.length - 1);
    setActive(next);
    (event.currentTarget.children[next] as HTMLElement).focus();
  };

  return (
    <>
      {asTable ? (
        <div className="so-table-wrap so-scroll-y" style={{ maxHeight: 234 }}>
          <table>
            <thead><tr><th scope="col">Date</th><th scope="col">Failures</th></tr></thead>
            <tbody>{data.map(item => <tr key={item.date}><td>{chartDate(item.date)}</td><td>{item.failures}</td></tr>)}</tbody>
          </table>
        </div>
      ) : (
        <>
          <div className="so-bars">
            {[0, max / 2, max].map(tick => <div key={tick} className="so-gridline" style={{ bottom: `${tick / max * 100}%` }}><span>{tick}</span></div>)}
            <div className="so-cols" onKeyDown={move}>
              {data.map((item, index) => {
                const label = `${chartDate(item.date)} · ${plural(item.failures, 'failure')}`;
                return (
                  <div key={item.date} className="so-col" role="img" aria-label={label} tabIndex={index === Math.min(active, data.length - 1) ? 0 : -1} {...tipProps(label)}>
                    <i className={item.failures ? 'has-value' : undefined} style={{ height: `${item.failures / max * 100}%` }} />
                  </div>
                );
              })}
            </div>
          </div>
          <div className={data.length === 1 ? 'so-xaxis is-single' : 'so-xaxis'}>{ticks.map(index => <span key={index}>{chartDate(data[index].date)}</span>)}</div>
        </>
      )}
      <button type="button" className="so-toggle" aria-pressed={asTable} onClick={() => setAsTable(value => !value)}>{asTable ? 'Show chart' : 'Show as table'}</button>
      {tooltip}
    </>
  );
}

export function RiskDonut({ data }: { data: { key: string; name: string; value: number }[] }) {
  const { tipProps, tooltip } = useTooltip();
  const total = data.reduce((sum, item) => sum + item.value, 0);
  const radius = 80;
  const circle = 2 * Math.PI * radius;
  const gap = data.filter(item => item.value).length > 1 ? 2.5 : 0;
  const color = (key: string) => RISKS.find(risk => risk.key === key)?.color ?? 'var(--so-series)';
  let offset = 0;

  return (
    <div className="so-donut-wrap">
      <div className="so-donut">
        <svg viewBox="0 0 196 196" role="img" aria-label={data.map(item => `${item.value} ${item.name}`).join(', ')}>
          {data.map(item => {
            if (!item.value) return null;
            const length = item.value / total * circle;
            const start = offset;
            offset += length;
            const label = `${item.name} · ${plural(item.value, 'drive')} (${(item.value / total * 100).toFixed(1)}%)`;
            return <circle key={item.key} data-tip={label} cx="98" cy="98" r={radius} style={{ stroke: color(item.key) }}
              strokeDasharray={`${Math.max(length - gap, 1)} ${circle}`} strokeDashoffset={-start} {...tipProps(label)} />;
          })}
        </svg>
        <div className="so-donut-center"><div className="so-num">{total.toLocaleString()}</div><div className="so-sub">scored drives</div></div>
      </div>
      <ul className="so-legend is-column">
        {data.map(item => <li key={item.key}><span className="so-key" style={{ background: color(item.key) }} />{item.name}<b>{item.value.toLocaleString()}</b></li>)}
      </ul>
      {tooltip}
    </div>
  );
}

type ModelRisk = { model: string; LOW: number; MEDIUM: number; HIGH: number };

export function RiskByModel({ data }: { data: ModelRisk[] }) {
  const [counts, setCounts] = useState(false);
  const { tipProps, tooltip } = useTooltip();
  const rows = data.map(row => ({ ...row, total: row.LOW + row.MEDIUM + row.HIGH })).sort((a, b) => b.total - a.total);
  const max = Math.max(1, rows[0]?.total ?? 0);

  return (
    <>
      <ul className="so-legend" aria-label="Chart legend">
        {RISKS.map(risk => <li key={risk.key}><span className="so-key" style={{ background: risk.color }} />{risk.label}</li>)}
      </ul>
      <div className="so-hrows so-scroll-y">
        {rows.map(row => (
          <div className="so-hrow" key={row.model}>
            <span title={row.model}>{row.model}</span>
            <span className="so-track" style={{ width: `${row.total / max * 100}%` }}>
              {RISKS.map(risk => row[risk.key] > 0 && (
                <i key={risk.key} style={{ flex: row[risk.key], background: risk.color }}
                  {...tipProps(`${row.model} · ${row[risk.key]} ${risk.label.toLowerCase()} risk`)} />
              ))}
            </span>
            <span>{row.total.toLocaleString()}</span>
          </div>
        ))}
      </div>
      <div className="so-table-wrap so-scroll-y" id="so-model-counts" hidden={!counts}>
        <table>
          <thead><tr><th scope="col">Drive model</th>{RISKS.map(risk => <th scope="col" key={risk.key}>{risk.label}</th>)}<th scope="col">Total</th></tr></thead>
          <tbody>{rows.map(row => <tr key={row.model}><td>{row.model}</td>{RISKS.map(risk => <td key={risk.key}>{row[risk.key]}</td>)}<td>{row.total}</td></tr>)}</tbody>
        </table>
      </div>
      <button type="button" className="so-toggle" aria-expanded={counts} aria-controls="so-model-counts" onClick={() => setCounts(value => !value)}>{counts ? 'Hide counts ▴' : 'Show counts ▾'}</button>
      {tooltip}
    </>
  );
}

export function ShapChart({ values }: { values: { feature: string; normalized_pct: number }[] }) {
  const [details, setDetails] = useState(false);
  const { tipProps, tooltip } = useTooltip();
  const max = Math.max(...values.map(value => value.normalized_pct), 0) || 1;

  return (
    <div className="so-shap">
      <div className="so-hrows">
        {values.map(value => (
          <div className="so-hrow" key={value.feature}>
            <span title={`${smartLabel(value.feature)} (${value.feature})`}>{smartLabel(value.feature)}</span>
            <span className="so-track" style={{ width: `${value.normalized_pct / max * 100}%` }}>
              <i style={{ flex: 1 }} {...tipProps(`${smartLabel(value.feature)} · ${value.normalized_pct}% SHAP share`)} />
            </span>
            <span>{value.normalized_pct}%</span>
          </div>
        ))}
      </div>
      <div className="so-table-wrap" id="so-shap-keys" hidden={!details}>
        <table>
          <thead><tr><th scope="col">Feature</th><th scope="col">SMART key</th><th scope="col">Share</th></tr></thead>
          <tbody>{values.map(value => <tr key={value.feature}><td>{smartLabel(value.feature)}</td><td>{value.feature}</td><td>{value.normalized_pct}%</td></tr>)}</tbody>
        </table>
      </div>
      <button type="button" className="so-toggle" aria-expanded={details} aria-controls="so-shap-keys" onClick={() => setDetails(value => !value)}>{details ? 'Hide SMART keys ▴' : 'Show SMART keys ▾'}</button>
      {tooltip}
    </div>
  );
}
