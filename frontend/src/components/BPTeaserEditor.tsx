/**
 * BPTeaserEditor — inline editor for `BusinessPlan.teaser_md`.
 *
 * Renders inside the BP options menu. Loads the current teaser, lets the
 * entrepreneur edit it, saves on blur or Save click. Hint text reminds
 * them the teaser is visible to investors regardless of BP privacy tier.
 */

import { useEffect, useState } from 'react';
import { Loader2, Sparkles } from 'lucide-react';
import { updateBusinessPlan, getBusinessPlanStructure } from '../services/api';
import { toast } from './Toast';

interface Props {
  entrepreneurId: string;
  bpId: string;
}

export function BPTeaserEditor({ entrepreneurId, bpId }: Props) {
  const [value, setValue] = useState('');
  const [loaded, setLoaded] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    getBusinessPlanStructure(entrepreneurId, bpId)
      .then((bp) => {
        if (!alive) return;
        const t = (bp as { teaser_md?: string | null }).teaser_md ?? '';
        setValue(t);
        setLoaded(t);
      })
      .catch(() => {
        /* leave empty on failure */
      })
      .finally(() => alive && setLoading(false));
    return () => {
      alive = false;
    };
  }, [entrepreneurId, bpId]);

  const dirty = value.trim() !== (loaded ?? '').trim();

  const save = async () => {
    if (!dirty) return;
    setSaving(true);
    try {
      await updateBusinessPlan(entrepreneurId, bpId, {
        teaser_md: value.trim(),
      });
      setLoaded(value.trim());
      toast.success('Teaser saved');
    } catch (err) {
      console.error('Save teaser failed:', err);
      toast.error('Could not save teaser');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="px-2 py-1.5">
      <div className="flex items-center gap-1.5 text-[11px] font-medium uppercase tracking-wide text-gray-500 mb-1.5 px-1">
        <Sparkles className="w-3 h-3 text-emerald-600" />
        Public teaser
      </div>
      {loading ? (
        <div className="flex items-center gap-2 text-xs text-gray-500 px-1 py-1.5">
          <Loader2 className="w-3 h-3 animate-spin" /> Loading…
        </div>
      ) : (
        <>
          <textarea
            value={value}
            onChange={(e) => setValue(e.target.value)}
            placeholder="A 1–2 sentence hook visible to investors regardless of privacy tier."
            rows={3}
            className="w-full text-xs px-2 py-1.5 border border-gray-200 rounded focus:ring-1 focus:ring-primary outline-none resize-none"
          />
          <div className="flex items-center justify-between mt-1.5">
            <p className="text-[10px] text-gray-400 leading-snug pr-2">
              Visible to all investors browsing your profile, even when this
              BP is private. Don't paste anything sensitive here.
            </p>
            <button
              onClick={save}
              disabled={!dirty || saving}
              className="text-[11px] bg-primary hover:bg-primary/90 disabled:opacity-40 text-white px-2 py-1 rounded font-medium shrink-0"
            >
              {saving ? '…' : dirty ? 'Save' : 'Saved'}
            </button>
          </div>
        </>
      )}
    </div>
  );
}
