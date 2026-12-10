import React, { useState } from 'react';
import { KeyRound, UserCircle } from 'lucide-react';
import { apiRequest } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { ErrorBanner } from '../components/StateViews';

export const ProfilePage: React.FC = () => {
  const { user, refreshUser } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name || '');
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [msg, setMsg] = useState('');
  const [error, setError] = useState('');

  const handleProfileSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setError('');
    try {
      await apiRequest('/auth/me', {
        method: 'PUT',
        body: JSON.stringify({ full_name: fullName }),
      });
      await refreshUser();
      setMsg('Profile updated successfully.');
    } catch (err: any) {
      setError(err.message || 'Failed to update profile.');
    }
  };

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setMsg('');
    setError('');
    try {
      await apiRequest('/auth/change-password', {
        method: 'POST',
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
      });
      setCurrentPassword('');
      setNewPassword('');
      setMsg('Password changed successfully.');
    } catch (err: any) {
      setError(err.message || 'Failed to change password.');
    }
  };

  return (
    <div className="page profile-page">
      <div>
        <h1>Profile</h1>
        <p className="text-sm text-slate-600 mt-0.5">Manage your account details and security credentials.</p>
      </div>

      {error && <ErrorBanner message={error} />}
      {msg && (
        <div className="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-800 text-sm">
          {msg}
        </div>
      )}

      <div className="split-equal">
      <form onSubmit={handleProfileSave} className="surface p-6 space-y-4">
        <h2 className="text-sm font-semibold text-slate-800 flex items-center gap-2">
          <UserCircle className="w-4 h-4 text-blue-700" />
          Account Information
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs text-slate-600 mb-1">Full Name</label>
            <input
              type="text"
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              required
              className="w-full px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
            />
          </div>
          <div>
            <label className="block text-xs text-slate-600 mb-1">Email (Read-only)</label>
            <input
              type="email"
              value={user?.email || ''}
              disabled
              className="w-full px-3 py-2 bg-slate-50 border border-slate-200 rounded-lg text-sm text-slate-600"
            />
          </div>
        </div>
        <p className="text-xs text-slate-600">
          Role: <span className="uppercase font-semibold text-blue-800">{user?.role}</span>
        </p>
        <button type="submit" className="px-4 py-2 rounded-lg bg-blue-700 hover:bg-blue-800 text-white text-xs font-semibold">
          Save Profile
        </button>
      </form>

      <form onSubmit={handlePasswordChange} className="surface p-6 space-y-4">
        <h2 className="text-sm font-semibold text-slate-800 flex items-center gap-2">
          <KeyRound className="w-4 h-4 text-blue-700" />
          Change Password
        </h2>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <input
            type="password"
            value={currentPassword}
            onChange={(e) => setCurrentPassword(e.target.value)}
            required
            placeholder="Current Password"
            className="px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
          />
          <input
            type="password"
            value={newPassword}
            onChange={(e) => setNewPassword(e.target.value)}
            required
            minLength={8}
            placeholder="New Password (min 8 chars)"
            className="px-3 py-2 bg-slate-50 border border-slate-300 rounded-lg text-sm text-slate-900"
          />
        </div>
        <button type="submit" className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-blue-50 text-slate-900 text-xs font-semibold">
          Update Password
        </button>
      </form>
    </div>
    </div>
  );
};
