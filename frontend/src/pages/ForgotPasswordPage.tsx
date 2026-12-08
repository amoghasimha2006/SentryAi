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
    <div className="min-h-screen bg-[#0B1120] flex items-center justify-center p-4">
      <div className="w-full max-w-md bg-[#111827] border border-slate-800 rounded-2xl p-8">
        <div className="flex items-center gap-3 mb-6">
          <ShieldAlert className="w-7 h-7 text-cyan-400" />
          <h1 className="text-xl font-bold text-white">Reset Password</h1>
        </div>
        <p className="text-sm text-slate-400 mb-5">
          Enter your registered email to receive a password reset token.
        </p>

        {error && <div className="mb-4"><ErrorBanner message={error} /></div>}

        {message && (
          <div className="mb-4 p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs space-y-2">
            <p>{message}</p>
            {devToken && (
              <div className="pt-2 border-t border-emerald-500/20">
                <p className="font-semibold text-amber-300">Local Development Reset Token:</p>
                <code className="block mt-1 p-2 rounded bg-[#0B1120] text-cyan-300 break-all">{devToken}</code>
                <Link
                  to={`/reset-password?token=${encodeURIComponent(devToken)}`}
                  className="inline-block mt-2 text-cyan-400 underline font-semibold"
                >
                  Proceed to Reset Password &rarr;
                </Link>
              </div>
            )}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="relative">
            <Mail className="w-4 h-4 text-slate-500 absolute left-3 top-3" />
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              placeholder="engineer@datacenter.org"
              className="w-full pl-10 pr-3 py-2.5 bg-[#0B1120] border border-slate-700 rounded-lg text-sm text-slate-100 focus:outline-none focus:border-cyan-500"
            />
          </div>
          <button
            type="submit"
            disabled={submitting}
            className="w-full py-2.5 rounded-lg bg-cyan-600 hover:bg-cyan-500 disabled:opacity-50 text-white font-semibold text-sm"
          >
            {submitting ? 'Submitting...' : 'Request Reset Token'}
          </button>
        </form>

        <div className="mt-6 flex justify-between text-xs text-slate-400">
          <Link to="/login" className="text-cyan-400 hover:underline">Back to Login</Link>
          <Link to="/reset-password" className="text-cyan-400 hover:underline">Have a token?</Link>
        </div>
      </div>
    </div>
  );
};
