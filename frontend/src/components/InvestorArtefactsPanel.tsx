/**
 * InvestorArtefactsPanel — list + download + delete the investor's
 * transform outputs (memos, scorecards, …).
 *
 * Used on InvestorWorkspacePage (full list) and via a "Transform"
 * dropdown on InvestorBPViewPage (kicks the transform).
 */

import { useState, useEffect, useCallback } from 'react';
import {
  Download,
  Loader2,
  Trash2,
  FileText,
  FileSpreadsheet,
  ChevronDown,
  ChevronRight,
  Sparkles,
} from 'lucide-react';
import {
  listArtefacts,
  downloadArtefact,
  deleteArtefact,
  type Artefact,
} from '../services/investorApi';
import { toast } from './Toast';
import { confirmDialog } from './ConfirmDialog';

interface Props {
  investorId: string;
  refreshKey?: number;
  defaultOpen?: boolean;
}

export function InvestorArtefactsPanel({
  investorId,
  refreshKey,
  defaultOpen = true,
}: Props) {
  const [items, setItems] = useState<Artefact[]>([]);
  const [loading, setLoading] = useState(true);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [open, setOpen] = useState(defaultOpen);

  const refresh = useCallback(async () => {
    if (!investorId) return;
    setLoading(true);
    try {
      const r = await listArtefacts(investorId);
      setItems(r.artefacts);
    } catch (err) {
      console.error('Load artefacts failed:', err);
    } finally {
      setLoading(false);
    }
  }, [investorId]);

  useEffect(() => {
    refresh();
  }, [refresh, refreshKey]);

  const handleDownload = async (a: Artefact) => {
    setBusyId(a.id);
    try {
      await downloadArtefact(investorId, a.id, a.filename);
    } catch (err) {
      console.error('Download failed:', err);
      toast.error('Download failed');
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (a: Artefact) => {
    if (!(await confirmDialog({ title: `Delete "${a.title}"?`, destructive: true }))) return;
    setBusyId(a.id);
    try {
      await deleteArtefact(investorId, a.id);
      setItems((p) => p.filter((x) => x.id !== a.id));
      toast.success('Deleted');
    } catch (err) {
      console.error('Delete failed:', err);
      toast.error('Could not delete');
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div className="border border-border rounded-lg bg-bg">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium text-ink hover:bg-bg-subtle rounded-t-lg"
      >
        <span className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-accent" />
          My artefacts
          <span className="text-xs text-ink-faint font-normal">
            ({items.length})
          </span>
        </span>
        {open ? (
          <ChevronDown className="w-4 h-4 text-ink-faint" />
        ) : (
          <ChevronRight className="w-4 h-4 text-ink-faint" />
        )}
      </button>

      {open && (
        <div className="border-t border-border p-3">
          {loading ? (
            <div className="flex items-center justify-center py-4 text-xs text-ink-muted">
              <Loader2 className="w-4 h-4 animate-spin mr-2" /> Loading…
            </div>
          ) : items.length === 0 ? (
            <div className="text-xs text-ink-faint py-4 text-center">
              No artefacts yet. Open a BP and run a transform (memo,
              scorecard) to generate one.
            </div>
          ) : (
            <ul className="space-y-1.5">
              {items.map((a) => {
                const Icon =
                  a.template_id === 'scorecard' ? FileSpreadsheet : FileText;
                return (
                  <li
                    key={a.id}
                    className="flex items-center gap-2 text-xs px-2 py-1.5 rounded hover:bg-bg-subtle"
                  >
                    <Icon className="w-4 h-4 text-accent shrink-0" />
                    <div className="min-w-0 flex-1">
                      <div className="text-ink font-medium truncate">
                        {a.title}
                      </div>
                      {/* Whose deal this is, not just which template made
                          it — the artefact list spans every company the
                          investor has transformed. */}
                      <div className="text-[10px] text-ink-faint truncate">
                        {a.template_label}
                        {a.bp_title && <> · from {a.bp_title}</>}
                        {(a.company || a.entrepreneur_name) && (
                          <>
                            {' · '}
                            <span className="text-ink-subtle">
                              {a.company || a.entrepreneur_name}
                            </span>
                            {a.company && a.entrepreneur_name && (
                              <> ({a.entrepreneur_name})</>
                            )}
                          </>
                        )}
                      </div>
                    </div>
                    <button
                      onClick={() => handleDownload(a)}
                      disabled={busyId === a.id}
                      className="p-1 text-accent hover:bg-accent-soft rounded disabled:opacity-50"
                      title="Download"
                    >
                      {busyId === a.id ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <Download className="w-3.5 h-3.5" />
                      )}
                    </button>
                    <button
                      onClick={() => handleDelete(a)}
                      disabled={busyId === a.id}
                      className="p-1 text-ink-faint hover:text-danger hover:bg-danger-soft rounded disabled:opacity-50"
                      title="Delete"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
