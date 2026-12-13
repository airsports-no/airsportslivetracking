import React, { forwardRef, useState } from 'react';
import { uploadGpxTrack } from '../api';

interface UploadGpxModalProps {
  contestId: number;
  navigationTaskId: number;
  contestantId: number;
  onUploaded: () => void;
}

const UploadGpxModal = forwardRef<HTMLDialogElement, UploadGpxModalProps>(
  ({ contestId, navigationTaskId, contestantId, onUploaded }, ref) => {
    const [file, setFile] = useState<File | null>(null);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState<string | null>(null);
    const [warning, setWarning] = useState<string | null>(null);

    const handleSubmit = async (event: React.FormEvent) => {
      event.preventDefault();
      if (!file) return;
      setBusy(true);
      setError(null);
      setWarning(null);
      try {
        const result = await uploadGpxTrack(contestId, navigationTaskId, contestantId, file);
        setFile(null);
        if (result.warning) {
          // The import is queued: stay open so the organiser reads which points of the file it will leave out
          setWarning(result.warning);
        } else {
          (ref as React.RefObject<HTMLDialogElement>).current?.close();
        }
        onUploaded();
      } catch (err: any) {
        setError(err.message || 'Failed to upload GPX track');
      } finally {
        setBusy(false);
      }
    };

    return (
      <dialog ref={ref} className="modal" onClose={() => setWarning(null)}>
        <div className="modal-box">
          <form method="dialog">
            <button type="button" className="btn btn-sm btn-circle btn-ghost absolute right-2 top-2" onClick={() => (ref as React.RefObject<HTMLDialogElement>).current?.close()}>
              ✕
            </button>
          </form>
          <h3 className="font-bold text-lg">Upload GPX track</h3>
          <p className="py-2 text-sm text-gray-500">
            Resets this contestant's existing track/score and replaces it with the uploaded FlightContest GPX file.
          </p>
          <form onSubmit={handleSubmit} className="flex flex-col gap-3">
            <input
              type="file"
              accept=".gpx"
              className="file-input file-input-bordered file-input-sm w-full"
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
            {error && <p className="text-error text-sm">{error}</p>}
            {warning && (
              <div role="alert" className="alert alert-warning text-sm">
                <span>{warning}</span>
              </div>
            )}
            <div className="modal-action">
              <button type="submit" className="btn btn-primary btn-sm" disabled={!file || busy}>
                {busy ? 'Uploading...' : 'Upload'}
              </button>
            </div>
          </form>
        </div>
        <form method="dialog" className="modal-backdrop">
          <button>close</button>
        </form>
      </dialog>
    );
  }
);

UploadGpxModal.displayName = 'UploadGpxModal';

export default UploadGpxModal;
