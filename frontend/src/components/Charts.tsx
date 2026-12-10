import type { ReactNode } from 'react';
import type { TooltipProps } from 'recharts';

export const chartColors = {
  blue: '#4265dc',
  violet: '#8256cf',
  teal: '#0e847f',
  rose: '#c64065',
  grid: '#e1e7f3',
  axis: '#586888',
  low: '#22845e',
  medium: '#b87515',
  high: '#c94264',
};

export const chartAxis = {
  axisLine: false,
  tickLine: false,
  tick: { fill: chartColors.axis, fontSize: 11 },
  tickMargin: 6,
};

export const lineCursor = { stroke: '#8ea0c6', strokeDasharray: '4 4' };

const smartLabels: Record<string, string> = {
  '1': 'Read error rate', '3': 'Spin-up time', '4': 'Start / stop count',
  '5': 'Reallocated sectors', '7': 'Seek error rate', '9': 'Power-on hours',
  '10': 'Spin retries', '12': 'Power cycles', '184': 'End-to-end errors',
  '187': 'Reported uncorrectable errors', '188': 'Command timeouts',
  '190': 'Airflow temperature', '192': 'Power-off retracts', '193': 'Load cycles',
  '194': 'Drive temperature', '196': 'Reallocation events', '197': 'Pending sectors',
  '198': 'Offline uncorrectable sectors', '199': 'Interface CRC errors',
  '240': 'Head flying hours', '241': 'Data written', '242': 'Data read',
};

export function smartLabel(key: string) {
  const match = /^smart_(\d+)(?:_(raw|normalized))?(.*)$/i.exec(key);
  if (!match) return ({ model: 'Drive model', capacity_bytes: 'Drive capacity' })[key] ?? key.replace(/_/g, ' ');
  const [, id, scale, suffix] = match;
  const detail = [scale === 'normalized' ? 'norm.' : scale, suffix ? suffix.replace(/^_/, '').replace(/_/g, ' ') : ''].filter(Boolean);
  return (smartLabels[id] ?? 'SMART ' + id) + (detail.length ? ' · ' + detail.join(', ') : '');
}

export function shortLabel(value: string, limit = 22) {
  return value.length > limit ? value.slice(0, limit - 1) + '…' : value;
}

export function chartDate(value: string) {
  const date = new Date(value.slice(0, 10) + 'T00:00:00Z');
  return Number.isNaN(date.valueOf()) ? value : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric', timeZone: 'UTC' });
}

export const formatChartValue = (value: number | string | undefined, unit = '') =>
  value == null ? 'Unavailable' : (typeof value === 'number' ? value.toLocaleString(undefined, { maximumFractionDigits: 6 }) : value) + unit;

type ChartTooltipProps = TooltipProps<number, string> & {
  unit?: string;
  labelFor?: (value: string) => string;
};

export function ChartTooltip({ active, payload, label, unit = '', labelFor = String }: ChartTooltipProps) {
  if (!active || !payload?.length) return null;
  const row = payload[0].payload;
  const heading = label ?? row?.name ?? row?.date;
  return (
    <div className="chart-tooltip">
      {heading != null && <p className="chart-tooltip-title">{labelFor(String(heading))}</p>}
      {row?.feature && <p className="mb-1 text-slate-600">{row.feature}</p>}
      {payload.map((item, index) => (
        <div className="chart-tooltip-row" key={String(item.dataKey ?? item.name) + index}>
          <span>{item.name}</span>
          <strong className="whitespace-nowrap tabular-nums">{formatChartValue(item.value, typeof item.unit === 'string' ? item.unit : unit)}</strong>
        </div>
      ))}
    </div>
  );
}

export function ChartLegend({ items }: { items: { name: string; color: string }[] }) {
  return (
    <ul className="chart-legend" aria-label="Chart legend">
      {items.map(item => <li key={item.name}><span className="chart-swatch" style={{ backgroundColor: item.color }} />{item.name}</li>)}
    </ul>
  );
}

export function ChartPanel({ title, description, children }: { title: string; description?: string; children: ReactNode }) {
  return (
    <section className="surface chart-panel" aria-label={title}>
      <header><h2>{title}</h2>{description && <p>{description}</p>}</header>
      {children}
    </section>
  );
}

export function ChartEmpty({ children }: { children: ReactNode }) {
  return <div className="chart-empty">{children}</div>;
}

