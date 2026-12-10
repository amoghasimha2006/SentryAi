import { ShieldAlert } from 'lucide-react';
import type { ReactNode } from 'react';

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <main className="auth-layout">
      <div className="auth-frame">
        <aside className="auth-preview" aria-label="About SentryAI">
          <div className="flex items-center gap-3">
            <span className="brand-mark"><ShieldAlert className="size-5" aria-hidden="true" /></span>
            <span className="text-lg font-bold tracking-tight">SentryAI</span>
          </div>
          <div>
            <h2>Drive health, in focus</h2>
            <p>Explore historical drive telemetry and see what contributed to each failure-risk score.</p>
          </div>
          <p className="border-t border-indigo-200 pt-4">HDD predictive-maintenance workspace</p>
        </aside>
        {children}
      </div>
    </main>
  );
}
