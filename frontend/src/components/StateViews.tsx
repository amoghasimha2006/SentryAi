import React from 'react';
import { AlertCircle, Inbox, Loader2 } from 'lucide-react';

export const LoadingState: React.FC<{ message?: string }> = ({ message = 'Loading telemetry...' }) => (
  <div className="state-view" role="status">
    <Loader2 className="size-5 animate-spin text-blue-700" aria-hidden="true" />
    <p className="text-sm">{message}</p>
  </div>
);

export const EmptyState: React.FC<{
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ title, description, action }) => (
  <div className="surface state-view">
    <Inbox className="size-6 text-blue-700" aria-hidden="true" />
    <h3 className="text-base font-bold text-slate-900">{title}</h3>
    <p className="max-w-md text-sm">{description}</p>
    {action && <div className="mt-2">{action}</div>}
  </div>
);

export const ErrorBanner: React.FC<{ message: string }> = ({ message }) => (
  <div className="error-banner flex items-start gap-3" role="alert">
    <AlertCircle className="size-5 shrink-0" aria-hidden="true" />
    <span>{message}</span>
  </div>
);
