import { Bar, BarChart, CartesianGrid, Cell, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { ChartEmpty, ChartLegend, ChartPanel, ChartTooltip, chartAxis, chartColors, shortLabel, smartLabel } from './Charts';

type FeatureValue = { feature: string; normalized_pct?: number; shap_value?: number };

export function FeatureChart({ title, description, values, signed = false }: {
  title: string;
  description?: string;
  values: FeatureValue[];
  signed?: boolean;
}) {
  const key = signed ? 'shap_value' : 'normalized_pct';
  return (
    <ChartPanel title={title} description={description}>
      {values.length === 0 ? <ChartEmpty>SHAP is unavailable for this selection.</ChartEmpty> : (
        <>
          <div className="chart-stage overflow-x-auto">
            <div style={{ minWidth: 245, height: Math.max(190, 32 * values.length + 34) }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={values} layout="vertical" accessibilityLayer margin={{ top: 2, bottom: 2, left: 0, right: 14 }}>
                  <CartesianGrid stroke={chartColors.grid} horizontal={false} />
                  <XAxis type="number" {...chartAxis} unit={signed ? undefined : '%'} />
                  <YAxis dataKey="feature" type="category" {...chartAxis} width={142} interval={0}
                    tickFormatter={key => shortLabel(smartLabel(key), 21)} />
                  <Tooltip cursor={false} wrapperStyle={{ outline: 'none' }} offset={12}
                    content={<ChartTooltip unit={signed ? '' : '%'} labelFor={smartLabel} />} />
                  {signed && <ReferenceLine x={0} stroke="#7688a9" />}
                  <Bar dataKey={key} name={signed ? 'Contribution' : 'Global SHAP share'} maxBarSize={15}
                    fill={chartColors.violet} isAnimationActive={false}>
                    {signed && values.map(value => (
                      <Cell key={value.feature} fill={(value.shap_value ?? 0) < 0 ? chartColors.teal : chartColors.violet} />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
          {signed && <ChartLegend items={[{ name: 'Lowers score', color: chartColors.teal }, { name: 'Raises score', color: chartColors.violet }]} />}
          <details className="mt-3 text-xs text-slate-600">
            <summary className="cursor-pointer font-semibold text-blue-700">Feature values and SMART keys</summary>
            <dl className="mt-2 divide-y divide-slate-200">
              {values.map(value => (
                <div key={value.feature} className="flex justify-between gap-2 py-1.5">
                  <dt>{smartLabel(value.feature)} <span className="font-mono">({value.feature})</span></dt>
                  <dd className="shrink-0 tabular-nums">{value[key] ?? 'Unavailable'}{!signed && value[key] != null ? '%' : ''}</dd>
                </div>
              ))}
            </dl>
          </details>
        </>
      )}
    </ChartPanel>
  );
}
