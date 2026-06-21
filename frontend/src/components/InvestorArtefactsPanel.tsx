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
    if (!confirm(`Delete "${a.title}"?`)) return;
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
    <div className="border border-gray-200 rounded-lg bg-white">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="w-full flex items-center justify-between px-3 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50 rounded-t-lg"
      >
        <span className="flex items-center gap-2">
          <Sparkles className="w-4 h-4 text-emerald-600" />
          My artefacts
          <span className="text-xs text-gray-400 font-normal">
            ({items.length})
          </span>
        </span>
        {open ? (
          <ChevronDown className="w-4 h-4 text-gray-400" />
        ) : (
          <ChevronRight className="w-4 h-4 text-gray-400" />
        )}
      </button>

      {open && (
        <div className="border-t border-gray-100 p-3">
          {loading ? (
            <div className="flex items-center justify-center py-4 text-xs text-gray-500">
              <Loader2 className="w-4 h-4 animate-spin mr-2" /> Loading…
            </div>
          ) : items.length === 0 ? (
            <div className="text-xs text-gray-400 py-4 text-center">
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
                    className="flex items-center gap-2 text-xs px-2 py-1.5 rounded hover:bg-gray-50"
                  >
                    <Icon className="w-4 h-4 text-emerald-700 shrink-0" />
                    <div className="min-w-0 flex-1">
                      <div className="text-gray-900 font-medium truncate">
                        {a.title}
                      </div>
                      <div className="text-[10px] text-gray-400 truncate">
                        {a.template_label}
                        {a.bp_title && <> · from {a.bp_title}</>}
                      </div>
                    </div>
                    <button
                      onClick={() => handleDownload(a)}
                      disabled={busyId === a.id}
                      className="p-1 text-emerald-700 hover:bg-emerald-50 rounded disabled:opacity-50"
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
                      className="p-1 text-gray-400 hover:text-red-500 hover:bg-red-50 rounded disabled:opacity-50"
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
