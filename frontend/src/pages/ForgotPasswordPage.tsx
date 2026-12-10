import { AuthLayout } from '../components/AuthLayout';
import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Mail, ShieldAlert } from 'lucide-react';
import { apiRequest } from '../api/client';
import { ErrorBanner } from '../components/StateViews';

export const ForgotPasswordPage: React.FC = () => {
  const [email, setEmail] = useState('');
  const [message, setMessage] = useState('');
  const [devToken, setDevToken] = useState<string | null>(null);
  const [error, setError] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError('');
    setMessage('');
    setDevToken(null);
    setSubmitting(true);
    try {
      const res = await apiRequest<{ message: string; dev_reset_token?: string | null }>('/auth/forgot-password', {
        method: 'POST',
        body: JSON.stringify({ email: email.trim() }),
      });
      setMessage(res.message);
      if (res.dev_reset_token) {
        setDevToken(res.dev_reset_token);
      }
    } catch (err: any) {
      setError(err?.message || 'Failed to request password reset.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <AuthLayout>
      <div className="auth-card">
        <div className="flex items-center gap-3 mb-6">
          <ShieldAlert className="w-7 h-7 text-blue-700" />
          <h1 className="text-xl font-bold text-slate-900">Reset Password</h1>
        </div>
        <p className="text-sm text-slate-600 mb-5">
          Enter your registered email to receive a password reset token.
        </p>

        {error && <div className="mb-4"><ErrorBanner message={error} /></div>}

        {message && (
          <div className="mb-4 p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 text-xs space-y-2">
            <p>{message}</p>
            {devToken && (
              <div className="pt-2 border-t border-emerald-500/20">
                <p className="font-semibold text-amber-900">Local Development Reset Token:</p>
                <code className="block mt-1 p-2 rounded bg-slate-50 text-blue-800 break-all">{devToken}</code>
                <Link
                  to={`/reset-password?token=${encodeURIComponent(devToken)}`}
                  className="inline-block mt-2 text-blue-700 underline font-semibold"
                >
                  Proceed to Reset Password &rarr;
                </Link>
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="relative">
            <Mail className="w-4 h-4 text-slate-600 absolute left-3 top-3" />
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              placeholder="engineer@datacenter.org"
              className="w-full pl-10 pr-3 py-2.5 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900 focus:outline-none focus:border-blue-500"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 rounded-lg bg-blue-700 hover:bg-blue-800 disabled:opacity-50 text-white font-semibold text-sm"
          >
            {submitting ? 'Submitting...' : 'Request Reset Token'}
          </button>
        </form>

        <div className="mt-6 flex justify-between text-xs text-slate-600">
          <Link to="/login" className="text-blue-700 hover:underline">Back to Login</Link>
          <Link to="/reset-password" className="text-blue-700 hover:underline">Have a token?</Link>
        </div>
      </div>
    </AuthLayout>
  );
};
