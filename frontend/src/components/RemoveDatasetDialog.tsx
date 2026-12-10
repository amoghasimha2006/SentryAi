import React, { useEffect, useId, useRef, useState } from 'react';
import { apiRequest } from '../api/client';
import type { Dataset } from '../types';
import { ErrorBanner } from './StateViews';

export function RemoveDatasetDialog({ dataset, onClose, onRemoved }: {
  dataset: Pick<Dataset, 'id' | 'name'>;
  onClose: () => void;
  onRemoved: (id: number) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const headingId = useId();
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (dialog.current && !dialog.current.open) dialog.current.showModal();
  }, []);

  const remove = async () => {
    setRemoving(true);
    setError('');
    try {
      await apiRequest(`/datasets/${dataset.id}?confirm=true`, { method: 'DELETE' });
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to remove dataset.');
      setRemoving(false);
      return;
    }
    dialog.current?.close();
    onRemoved(dataset.id);
  };

  return (
    <dialog ref={dialog} className="dataset-dialog" aria-labelledby={headingId} onClose={onClose}
      onCancel={event => { if (removing) event.preventDefault(); }}>
      <h2 id={headingId} className="text-lg font-bold">Remove this dataset?</h2>
      <p className="mt-2 break-words text-sm text-slate-700"><strong>{dataset.name}</strong> and any failed training attempts without saved results will be removed from history. Stored source files are retained.</p>
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
      <div className="mt-5 flex flex-wrap justify-end gap-2">
        <button type="button" className="button-secondary" disabled={removing} onClick={() => dialog.current?.close()}>Cancel</button>
        <button type="button" className="button-primary" disabled={removing} onClick={remove}>
          {removing ? 'Removing…' : 'Remove dataset'}
        </button>
      </div>
    </dialog>
  );
}
