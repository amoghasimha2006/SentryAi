import React from 'react';

interface RiskBadgeProps {
  category?: string | null;
  score?: number | null;
}

export const RiskBadge: React.FC<RiskBadgeProps> = ({ category, score }) => {
  if (!category) {
    return (
      <span className="inline-flex items-center px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-100 text-slate-600 border border-slate-300">
        Unscored
      </span>
    );
  }

  const styles: Record<string, string> = {
    LOW: 'bg-emerald-500/15 text-emerald-800 border-emerald-500/30',
    MEDIUM: 'bg-amber-500/15 text-amber-900 border-amber-500/30',
    HIGH: 'bg-rose-500/15 text-rose-800 border-rose-500/30',
  };

  const dotColors: Record<string, string> = {
    LOW: 'bg-emerald-400',
    MEDIUM: 'bg-amber-400',
    HIGH: 'bg-rose-400',
  };

  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-semibold border ${
        styles[category] || 'bg-slate-100 text-slate-700 border-slate-300'
      }`}
    >
      <span className={`w-1.5 h-1.5 rounded-full ${dotColors[category] || 'bg-slate-400'}`} />
      {category}
      {typeof score === 'number' ? ` (${score.toFixed(1)})` : ''}
    </span>
  );
};
