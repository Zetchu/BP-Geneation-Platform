/**
 * EntrepreneurDiscoverableToggle — flips `Entrepreneur.discoverable`.
 *
 * When ON: profile appears in the investor "Browse entrepreneurs" feed.
 * When OFF: investors must already have a follow / direct link to find
 * this entrepreneur. Existing follows survive a toggle-off.
 *
 * Renders as a small switch row inside the BP options menu.
 */

import { useEffect, useState } from 'react';
import { Eye, EyeOff, Loader2 } from 'lucide-react';
import { getEntrepreneur, updateEntrepreneur } from '../services/api';
import { toast } from './Toast';

interface Props {
  entrepreneurId: string;
}

export function EntrepreneurDiscoverableToggle({ entrepreneurId }: Props) {
  const [discoverable, setDiscoverable] = useState<boolean | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getEntrepreneur(entrepreneurId)
      .then((e) => {
        if (alive)
          setDiscoverable((e as { discoverable?: boolean }).discoverable ?? true);
      })
      .catch(() => alive && setDiscoverable(true))
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [entrepreneurId]);

  const toggle = async () => {
    if (discoverable === null || busy) return;
    const next = !discoverable;
    setDiscoverable(next); // optimistic
    setBusy(true);
    try {
      await updateEntrepreneur(entrepreneurId, { discoverable: next });
      toast.success(
        next
          ? 'Profile is now discoverable to investors'
          : 'Profile hidden from the investor browse feed',
      );
    } catch (err) {
      console.error('Update discoverable failed:', err);
      setDiscoverable(!next); // rollback
      toast.error('Could not update profile visibility');
    } finally {
      setBusy(false);
    }
  };

  if (loading) {
    return (
      <div className="px-3 py-2 flex items-center gap-2 text-xs text-ink-subtle">
        <Loader2 className="w-3 h-3 animate-spin" /> Loading profile…
      </div>
    );
  }

  return (
    <button
      type="button"
      onClick={toggle}
      disabled={busy}
      className="w-full flex items-center gap-2 px-3 py-2 text-sm text-left hover:bg-bg-subtle rounded disabled:opacity-60"
      title={
        discoverable
          ? 'Investors can find your profile in the browse feed'
          : 'Your profile is hidden from the browse feed'
      }
    >
      {discoverable ? (
        <Eye className="w-4 h-4 text-success" />
      ) : (
        <EyeOff className="w-4 h-4 text-ink-faint" />
      )}
      <span className="flex-1">
        Discoverable in browse
        <div className="text-[10px] text-ink-faint leading-tight">
          {discoverable
            ? 'Investors can see your name, company & teasers.'
            : 'Hidden — only direct links / existing follows reach you.'}
        </div>
      </span>
      <span
        className={`relative inline-flex h-4 w-7 items-center rounded-full transition-colors ${
          discoverable ? 'bg-success' : 'bg-border-strong'
        }`}
      >
        <span
          className={`inline-block h-3 w-3 transform rounded-full bg-white transition-transform ${
            discoverable ? 'translate-x-3.5' : 'translate-x-0.5'
          }`}
        />
      </span>
    </button>
  );
}
