import React from 'react';
import { AlertCircle, Inbox, Loader2 } from 'lucide-react';

export const LoadingState: React.FC<{ message?: string }> = ({ message = 'Loading telemetry...' }) => (
  <div className="flex flex-col items-center justify-center py-16 text-slate-400">
    <Loader2 className="w-8 h-8 animate-spin text-cyan-400 mb-3" />
    <p className="text-sm">{message}</p>
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ title, description, action }) => (
  <div className="bg-[#111827] border border-slate-800 rounded-xl p-10 text-center">
    <Inbox className="w-10 h-10 text-slate-500 mx-auto mb-3" />
    <h3 className="text-base font-semibold text-slate-200">{title}</h3>
    <p className="mt-1 text-sm text-slate-400 max-w-md mx-auto">{description}</p>
    {action && <div className="mt-5">{action}</div>}
  </div>
);

export const ErrorBanner: React.FC<{ message: string }> = ({ message }) => (
  <div className="flex items-start gap-3 bg-rose-500/10 border border-rose-500/30 text-rose-300 rounded-xl p-4 text-sm">
    <AlertCircle className="w-5 h-5 shrink-0 mt-0.5 text-rose-400" />
    <span>{message}</span>
  </div>
);
