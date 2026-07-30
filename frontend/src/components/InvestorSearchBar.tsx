/**
 * InvestorSearchBar — natural-language search over the investor's
 * visible BP universe. Calls the hybrid RAG endpoint and renders a
 * small results list under the bar.
 *
 * Press Enter to search. ESC to clear. Click a result to open the BP.
 */

import { useState, useEffect, useCallback, KeyboardEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Search,
  Sparkles,
  Loader2,
  ArrowRight,
  Tag,
  X,
  BookmarkPlus,
  Bookmark,
  Trash2,
} from 'lucide-react';
import {
  ragSearch,
  listSavedSearches,
  saveSearch,
  deleteSavedSearch,
  type RAGSearchResult,
  type SavedSearch,
} from '../services/investorApi';
import { toast } from './Toast';
import { confirmDialog } from './ConfirmDialog';

interface Props {
  investorId: string;
}

export function InvestorSearchBar({ investorId }: Props) {
  const navigate = useNavigate();
  const [query, setQuery] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<RAGSearchResult | null>(null);
  const [saved, setSaved] = useState<SavedSearch[]>([]);
  const [savingDialog, setSavingDialog] = useState(false);
  const [saveName, setSaveName] = useState('');

  const refreshSaved = useCallback(async () => {
    if (!investorId) return;
    try {
      const r = await listSavedSearches(investorId);
      setSaved(r.saved);
    } catch (err) {
      console.error('Failed to load saved searches:', err);
    }
  }, [investorId]);

  useEffect(() => {
    refreshSaved();
  }, [refreshSaved]);

  const runQuery = useCallback(
    async (q: string) => {
      const trimmed = q.trim();
      if (!trimmed) return;
      setBusy(true);
      setResult(null);
      try {
        const r = await ragSearch(investorId, trimmed, 8);
        setResult(r);
      } catch (err) {
        console.error('Search failed:', err);
        toast.error('Search failed — please retry');
      } finally {
        setBusy(false);
      }
    },
    [investorId],
  );

  const run = useCallback(() => runQuery(query), [runQuery, query]);

  const saveCurrent = async () => {
    const q = query.trim();
    const name = saveName.trim() || q.slice(0, 40);
    if (!q || !name) return;
    try {
      await saveSearch(investorId, name, q);
      toast.success('Search saved');
      setSavingDialog(false);
      setSaveName('');
      refreshSaved();
    } catch (err) {
      console.error('Save failed:', err);
      toast.error('Could not save search');
    }
  };

  const removeSaved = async (s: SavedSearch) => {
    if (!(await confirmDialog({ title: `Delete saved search "${s.name}"?`, destructive: true }))) return;
    try {
      await deleteSavedSearch(investorId, s.id);
      setSaved((p) => p.filter((x) => x.id !== s.id));
    } catch {
      toast.error('Could not delete saved search');
    }
  };

  const onKey = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') run();
    if (e.key === 'Escape') {
      setQuery('');
      setResult(null);
    }
  };

  return (
    <div className="bg-white rounded-xl shadow-sm border p-4 mb-6">
      <div className="flex items-center gap-2">
        <Sparkles className="w-4 h-4 text-emerald-600" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onKeyDown={onKey}
          placeholder='AI search — e.g., "B2B SaaS in MENA targeting fintech with seed-stage traction"'
          className="flex-1 outline-none bg-transparent text-sm placeholder-gray-400"
        />
        {query && !busy && (
          <button
            onClick={() => {
              setQuery('');
              setResult(null);
            }}
            className="p-1 text-gray-400 hover:text-gray-700"
            title="Clear"
          >
            <X className="w-4 h-4" />
          </button>
        )}
        {query.trim() && (
          <button
            onClick={() => {
              setSaveName(query.trim().slice(0, 40));
              setSavingDialog(true);
            }}
            className="p-1.5 text-emerald-700 hover:bg-emerald-50 rounded"
            title="Save this search"
          >
            <BookmarkPlus className="w-3.5 h-3.5" />
          </button>
        )}
        <button
          onClick={run}
          disabled={!query.trim() || busy}
          className="inline-flex items-center gap-1 bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white px-3 py-1.5 rounded text-xs font-medium"
        >
          {busy ? (
            <Loader2 className="w-3.5 h-3.5 animate-spin" />
          ) : (
            <Search className="w-3.5 h-3.5" />
          )}
          Search
        </button>
      </div>

      {/* Save dialog */}
      {savingDialog && (
        <div className="mt-3 p-3 border border-emerald-200 bg-emerald-50/40 rounded-lg flex items-center gap-2">
          <span className="text-xs text-gray-700 shrink-0">Save as:</span>
          <input
            type="text"
            value={saveName}
            onChange={(e) => setSaveName(e.target.value)}
            placeholder="A short name for this search"
            autoFocus
            className="flex-1 px-2 py-1 border border-emerald-200 rounded text-xs bg-white outline-none focus:ring-1 focus:ring-emerald-400"
            onKeyDown={(e) => {
              if (e.key === 'Enter') saveCurrent();
              if (e.key === 'Escape') {
                setSavingDialog(false);
                setSaveName('');
              }
            }}
          />
          <button
            onClick={saveCurrent}
            disabled={!saveName.trim()}
            className="text-xs bg-emerald-700 hover:bg-emerald-800 disabled:opacity-50 text-white px-3 py-1 rounded font-medium"
          >
            Save
          </button>
          <button
            onClick={() => {
              setSavingDialog(false);
              setSaveName('');
            }}
            className="text-xs text-gray-500 hover:text-gray-700"
          >
            Cancel
          </button>
        </div>
      )}

      {/* Saved searches chips */}
      {saved.length > 0 && (
        <div className="mt-3 flex flex-wrap gap-1.5">
          <span className="text-[10px] uppercase tracking-wider text-gray-400 self-center mr-1">
            saved
          </span>
          {saved.map((s) => (
            <span
              key={s.id}
              className="group inline-flex items-center gap-1 text-[11px] bg-gray-100 hover:bg-emerald-50 text-gray-700 px-2 py-0.5 rounded-full transition-colors"
            >
              <Bookmark className="w-3 h-3 text-emerald-700" />
              <button
                onClick={() => {
                  setQuery(s.query);
                  runQuery(s.query);
                }}
                title={s.query}
                className="hover:underline"
              >
                {s.name}
              </button>
              <button
                onClick={() => removeSaved(s)}
                className="opacity-0 group-hover:opacity-100 text-gray-400 hover:text-red-500"
                title="Remove"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
      )}

      {result && (
        <div className="mt-4 border-t pt-4">
          {/* Parsed filters chips */}
          {Object.keys(result.parsed.tag_filters || {}).length > 0 && (
            <div className="flex flex-wrap gap-1.5 mb-3">
              <span className="text-[10px] uppercase tracking-wider text-gray-400 self-center mr-1">
                filters
              </span>
              {Object.entries(result.parsed.tag_filters).flatMap(([ns, vals]) =>
                vals.map((v) => (
                  <span
                    key={`${ns}:${v}`}
                    className="inline-flex items-center gap-1 text-[11px] bg-blue-50 text-blue-700 px-2 py-0.5 rounded-full"
                  >
                    <Tag className="w-3 h-3" />
                    {ns}: {v}
                  </span>
                )),
              )}
            </div>
          )}

          {result.results.length === 0 ? (
            <div className="text-sm text-gray-500 py-3 text-center">
              No matches in your visible universe.
              {result.candidates_count === 0 && (
                <div className="text-[11px] text-gray-400 mt-1">
                  Tip: ask an entrepreneur to invite you, or visit a public BP.
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-2">
              <div className="text-[11px] text-gray-500 mb-1">
                {result.results.length} result
                {result.results.length === 1 ? '' : 's'}
                {' · '}
                {result.candidates_count} candidate
                {result.candidates_count === 1 ? '' : 's'} after access &
                tag filters
              </div>
              {result.results.map((hit) => (
                <button
                  key={hit.bp_id}
                  onClick={() =>
                    navigate(`/investor/${investorId}/bp/${hit.bp_id}`)
                  }
                  className="w-full text-left bg-gray-50 hover:bg-emerald-50 border border-gray-200 hover:border-emerald-200 rounded-lg p-3 transition-colors group"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="flex items-center gap-2 flex-wrap">
                        <h3 className="text-sm font-semibold text-gray-900 truncate group-hover:text-emerald-800">
                          {hit.title}
                        </h3>
                        {hit.rerank_score !== null &&
                          hit.rerank_score !== undefined && (
                            <span
                              className={`text-[10px] px-1.5 py-0.5 rounded font-bold ${
                                (hit.rerank_score ?? 0) >= 7
                                  ? 'bg-emerald-100 text-emerald-700'
                                  : (hit.rerank_score ?? 0) >= 4
                                    ? 'bg-amber-100 text-amber-700'
                                    : 'bg-gray-200 text-gray-500'
                              }`}
                            >
                              FIT {hit.rerank_score}/10
                            </span>
                          )}
                      </div>
                      <div className="text-[11px] text-gray-500 truncate mt-0.5">
                        {hit.entrepreneur_name}
                        {hit.company && <> · {hit.company}</>}
                        {hit.match_card_tab && (
                          <>
                            {' · matched in '}
                            <span className="text-gray-700">
                              {hit.match_card_tab} / {hit.match_card_title}
                            </span>
                          </>
                        )}
                      </div>
                      {hit.rerank_rationale && (
                        <p className="text-xs text-gray-600 mt-1.5 italic">
                          {hit.rerank_rationale}
                        </p>
                      )}
                    </div>
                    <ArrowRight className="w-4 h-4 text-gray-300 group-hover:text-emerald-700 shrink-0 mt-1 transition-colors" />
                  </div>
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
