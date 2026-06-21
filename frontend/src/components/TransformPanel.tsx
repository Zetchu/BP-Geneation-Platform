/**
 * TransformPanel — modal launched by the Transform button on the
 * investor BP view.
 *
 * Lists:
 *   • Built-in templates (memo, scorecard) — shipped with the platform
 *   • My templates — files in storage classified as kind=template
 *   • My methodologies — multi-select to refine the transform
 * + an optional freeform `instructions` field
 *
 * On Run: POST /investors/{iid}/bps/{bpId}/transform with either
 *   { template_id }            → built-in path
 *   { doc_ids: [t, ...m], instructions }  → custom storage path
 *
 * On success: shows the artefact filename + gap count and lets the user
 * open Storage to download.
 */

import { useEffect, useState, useMemo } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  X,
  Loader2,
  ArrowRight,
  Sparkles,
  FileSpreadsheet,
  FileText,
  BookOpenText,
  AlertTriangle,
  CheckCircle2,
} from 'lucide-react';
import {
  listTemplates,
  listStorageFiles,
  type TemplateInfo,
  type StorageFile,
} from '../services/investorApi';
import api from '../services/api';
import { toast } from './Toast';

interface Props {
  investorId: string;
  bpId: string;
  bpTitle: string;
  open: boolean;
  onClose: () => void;
  onArtefactCreated?: () => void;
}

interface TransformResult {
  artefact_id?: string;
  artefact_filename?: string;
  filled_count?: number;
  fields_total?: number;
  gaps?: { sheet: string; cell: string; label: string }[];
  // Built-in path returns a different shape
  id?: string;
  filename?: string;
  title?: string;
  template_label?: string;
  size?: number;
}

type Mode = 'builtin' | 'custom';

export function TransformPanel({
  investorId,
  bpId,
  bpTitle,
  open,
  onClose,
  onArtefactCreated,
}: Props) {
  const navigate = useNavigate();
  const [mode, setMode] = useState<Mode>('builtin');
  const [builtins, setBuiltins] = useState<TemplateInfo[]>([]);
  const [storageFiles, setStorageFiles] = useState<StorageFile[]>([]);
  const [loading, setLoading] = useState(false);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<TransformResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const [selectedBuiltin, setSelectedBuiltin] = useState<string | null>(null);
  const [selectedTemplate, setSelectedTemplate] = useState<string | null>(null);
  const [selectedMethodologies, setSelectedMethodologies] = useState<Set<string>>(
    new Set(),
  );
  const [instructions, setInstructions] = useState('');

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setError(null);
    setResult(null);
    Promise.all([
      listTemplates(),
      listStorageFiles(investorId).then((r) => r.files),
    ])
      .then(([b, files]) => {
        setBuiltins(b);
        setStorageFiles(files);
        // Auto-pick first kind=template if any
        const firstTemplate = files.find((f) => f.kind === 'template');
        if (firstTemplate) {
          setMode('custom');
          setSelectedTemplate(firstTemplate.id);
        } else {
          setMode('builtin');
          setSelectedBuiltin(b[0]?.id ?? null);
        }
      })
      .catch((err) => {
        console.error('Load failed:', err);
        setError('Could not load templates and storage.');
      })
      .finally(() => setLoading(false));
  }, [open, investorId]);

  const myTemplates = useMemo(
    () => storageFiles.filter((f) => f.kind === 'template'),
    [storageFiles],
  );
  const myMethodologies = useMemo(
    () => storageFiles.filter((f) => f.kind === 'methodology'),
    [storageFiles],
  );

  const toggleMethodology = (id: string) => {
    setSelectedMethodologies((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const canRun =
    mode === 'builtin'
      ? !!selectedBuiltin
      : !!selectedTemplate;

  const run = async () => {
    setRunning(true);
    setError(null);
    setResult(null);
    try {
      const body =
        mode === 'builtin'
          ? { template_id: selectedBuiltin }
          : {
              doc_ids: [
                selectedTemplate!,
                ...Array.from(selectedMethodologies),
              ],
              instructions: instructions.trim() || undefined,
            };
      const r = await api.post(
        `/investors/${investorId}/bps/${bpId}/transform`,
        body,
      );
      setResult(r.data);
      toast.success('Transform complete — saved as artefact.');
      onArtefactCreated?.();
    } catch (err: unknown) {
      const e = err as { response?: { data?: { detail?: string } } };
      setError(e.response?.data?.detail ?? 'Transform failed');
    } finally {
      setRunning(false);
    }
  };

  const close = () => {
    if (running) return;
    onClose();
  };

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40"
      style={{ backdropFilter: 'blur(4px)' }}
      onClick={close}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        className="bg-bg border border-border rounded-xl shadow-lg overflow-hidden flex flex-col"
        style={{ width: '92vw', maxWidth: 720, maxHeight: '85vh' }}
      >
        {/* Header */}
        <header
          className="flex items-center justify-between border-b border-border"
          style={{ padding: '14px 18px' }}
        >
          <div>
            <div
              className="tracking-widest-em text-ink-faint"
              style={{ fontSize: 10 }}
            >
              TRANSFORM
            </div>
            <h2 className="m-0 hero-display" style={{ fontSize: 22 }}>
              {bpTitle}
            </h2>
          </div>
          <button
            onClick={close}
            disabled={running}
            className="text-ink-faint hover:text-ink hover:bg-bg-muted rounded-md transition-colors p-1.5 disabled:opacity-50"
          >
            <X className="w-4 h-4" />
          </button>
        </header>

        {/* Body */}
        <div
          className="flex-1 overflow-y-auto thin-scroll"
          style={{ padding: 18 }}
        >
          {loading ? (
            <div className="flex items-center justify-center py-10">
              <Loader2 className="w-6 h-6 animate-spin text-ink-faint" />
            </div>
          ) : (
            <>
              {/* Mode toggle */}
              <div
                className="grid bg-bg-muted rounded-md p-0.5 mb-4"
                style={{ gridTemplateColumns: '1fr 1fr' }}
              >
                <button
                  type="button"
                  onClick={() => setMode('builtin')}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-md transition-all ${
                    mode === 'builtin'
                      ? 'bg-bg text-ink shadow-sm font-medium'
                      : 'text-ink-muted hover:text-ink'
                  }`}
                  style={{ height: 30, fontSize: 12 }}
                >
                  <Sparkles className="w-3.5 h-3.5" />
                  Built-in
                </button>
                <button
                  type="button"
                  onClick={() => setMode('custom')}
                  className={`inline-flex items-center justify-center gap-1.5 rounded-md transition-all ${
                    mode === 'custom'
                      ? 'bg-bg text-ink shadow-sm font-medium'
                      : 'text-ink-muted hover:text-ink'
                  } ${myTemplates.length === 0 ? 'opacity-50' : ''}`}
                  style={{ height: 30, fontSize: 12 }}
                  disabled={myTemplates.length === 0}
                >
                  <FileSpreadsheet className="w-3.5 h-3.5" />
                  My template ({myTemplates.length})
                </button>
              </div>

              {mode === 'builtin' && (
                <div className="flex flex-col gap-2">
                  {builtins.map((t) => (
                    <BuiltinRow
                      key={t.id}
                      template={t}
                      selected={selectedBuiltin === t.id}
                      onClick={() => setSelectedBuiltin(t.id)}
                    />
                  ))}
                </div>
              )}

              {mode === 'custom' && (
                <div className="flex flex-col gap-4">
                  <Section
                    title="Template"
                    sub="Pick the file the agent should fill (kind = template)"
                  >
                    {myTemplates.length === 0 ? (
                      <EmptyMsg
                        text="No templates in your storage yet. Upload an XLSX with labels in column A and the agent will fill the empty cells."
                      />
                    ) : (
                      <div className="flex flex-col gap-1.5">
                        {myTemplates.map((f) => (
                          <FileRow
                            key={f.id}
                            file={f}
                            selected={selectedTemplate === f.id}
                            onClick={() => setSelectedTemplate(f.id)}
                          />
                        ))}
                      </div>
                    )}
                  </Section>

                  <Section
                    title="Methodologies (optional)"
                    sub="Multi-select. Their text is passed to the agent as guidance for mapping."
                  >
                    {myMethodologies.length === 0 ? (
                      <EmptyMsg text="No methodology docs uploaded yet." />
                    ) : (
                      <div className="flex flex-col gap-1.5">
                        {myMethodologies.map((f) => (
                          <FileRow
                            key={f.id}
                            file={f}
                            selected={selectedMethodologies.has(f.id)}
                            onClick={() => toggleMethodology(f.id)}
                            multiSelect
                          />
                        ))}
                      </div>
                    )}
                  </Section>

                  <Section
                    title="Instructions (optional)"
                    sub="Freeform guidance for the agent — e.g. 'use the strict policy', 'skip risk section'."
                  >
                    <textarea
                      value={instructions}
                      onChange={(e) => setInstructions(e.target.value)}
                      rows={2}
                      placeholder="Additional instructions for the agent…"
                      className="w-full bg-bg border border-border-strong rounded-sm px-3 py-2 outline-none focus:border-accent focus:shadow-glow transition-all resize-none"
                      style={{ fontSize: 12.5 }}
                    />
                  </Section>
                </div>
              )}

              {/* Error */}
              {error && (
                <div
                  className="flex items-start gap-2 mt-3 rounded-sm border border-danger/30 bg-danger-soft text-danger"
                  style={{ padding: '8px 10px', fontSize: 12 }}
                >
                  <AlertTriangle className="w-4 h-4 mt-0.5 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              {/* Result */}
              {result && (
                <div
                  className="mt-3 rounded-sm border border-success/30 bg-success-soft"
                  style={{ padding: '12px' }}
                >
                  <div className="flex items-start gap-2 text-success">
                    <CheckCircle2 className="w-4 h-4 mt-0.5 shrink-0" />
                    <div className="text-ink" style={{ fontSize: 12.5 }}>
                      <div className="font-medium">
                        {result.artefact_filename || result.filename || result.title}
                      </div>
                      {result.filled_count !== undefined && (
                        <div className="text-ink-muted" style={{ fontSize: 11.5 }}>
                          Filled {result.filled_count}/{result.fields_total} fields
                          {result.gaps && result.gaps.length > 0 && (
                            <> · {result.gaps.length} gaps</>
                          )}
                        </div>
                      )}
                    </div>
                  </div>
                  {result.gaps && result.gaps.length > 0 && (
                    <details className="mt-2">
                      <summary
                        className="cursor-pointer text-ink-muted hover:text-ink"
                        style={{ fontSize: 11 }}
                      >
                        View gaps ({result.gaps.length})
                      </summary>
                      <ul className="m-0 mt-1.5 pl-4" style={{ fontSize: 11 }}>
                        {result.gaps.slice(0, 12).map((g) => (
                          <li
                            key={`${g.sheet}-${g.cell}`}
                            className="text-ink-muted"
                          >
                            <span className="font-mono">{g.sheet}!{g.cell}</span> · {g.label}
                          </li>
                        ))}
                        {result.gaps.length > 12 && (
                          <li className="text-ink-faint">
                            +{result.gaps.length - 12} more
                          </li>
                        )}
                      </ul>
                    </details>
                  )}
                  <div className="flex justify-end mt-3">
                    <button
                      onClick={() => navigate(`/investor/${investorId}/storage`)}
                      className="inline-flex items-center gap-1.5 rounded-sm bg-ink text-bg hover:opacity-90 transition-opacity"
                      style={{ height: 28, padding: '0 10px', fontSize: 12 }}
                    >
                      Open Storage <ArrowRight className="w-3 h-3" />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Footer */}
        <footer
          className="flex items-center justify-between border-t border-border bg-bg-subtle"
          style={{ padding: '12px 18px' }}
        >
          <button
            onClick={close}
            disabled={running}
            className="text-ink-muted hover:text-ink"
            style={{ fontSize: 12 }}
          >
            {result ? 'Done' : 'Cancel'}
          </button>
          {!result && (
            <button
              onClick={run}
              disabled={!canRun || running || loading}
              className="inline-flex items-center gap-1.5 rounded-sm bg-accent text-white hover:bg-accent-hover disabled:opacity-50 transition-colors"
              style={{ height: 32, padding: '0 14px', fontSize: 13, fontWeight: 500 }}
            >
              {running ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Sparkles className="w-3.5 h-3.5" />
              )}
              {running ? 'Transforming…' : 'Run transform'}
            </button>
          )}
        </footer>
      </div>
    </div>
  );
}

// ─── helpers ─────────────────────────────────────────────────────────

function Section({
  title,
  sub,
  children,
}: {
  title: string;
  sub: string;
  children: React.ReactNode;
}) {
  return (
    <div>
      <div
        className="tracking-widest-em text-ink-faint mb-1"
        style={{ fontSize: 10 }}
      >
        {title}
      </div>
      <div className="text-ink-muted m-0 mb-2" style={{ fontSize: 11.5 }}>
        {sub}
      </div>
      {children}
    </div>
  );
}

function BuiltinRow({
  template,
  selected,
  onClick,
}: {
  template: TemplateInfo;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      className={`text-left bg-bg border rounded-md transition-colors ${
        selected ? 'border-accent bg-accent-soft' : 'border-border hover:border-border-strong'
      }`}
      style={{ padding: 10 }}
    >
      <div
        className="font-medium text-ink flex items-center gap-2"
        style={{ fontSize: 13 }}
      >
        <FileText className="w-3.5 h-3.5 text-accent" />
        {template.label}
        {selected && (
          <CheckCircle2 className="w-3.5 h-3.5 ml-auto text-accent" />
        )}
      </div>
      <div className="text-ink-muted m-0 mt-1" style={{ fontSize: 11.5 }}>
        {template.description}
      </div>
    </button>
  );
}

function FileRow({
  file,
  selected,
  onClick,
  multiSelect = false,
}: {
  file: StorageFile;
  selected: boolean;
  onClick: () => void;
  multiSelect?: boolean;
}) {
  const Icon = file.kind === 'methodology' ? BookOpenText : FileSpreadsheet;
  return (
    <button
      type="button"
      onClick={onClick}
      className={`text-left flex items-center gap-2.5 bg-bg border rounded-md transition-colors ${
        selected
          ? 'border-accent bg-accent-soft'
          : 'border-border hover:border-border-strong'
      }`}
      style={{ padding: '8px 10px' }}
    >
      <Icon className="w-3.5 h-3.5 text-ink-muted shrink-0" />
      <span
        className="font-medium text-ink truncate min-w-0 flex-1"
        style={{ fontSize: 12.5 }}
      >
        {file.name}
      </span>
      {multiSelect && (
        <span
          className={`rounded-sm border ${
            selected
              ? 'bg-accent border-accent'
              : 'bg-bg border-border-strong'
          }`}
          style={{ width: 14, height: 14, display: 'inline-flex', alignItems: 'center', justifyContent: 'center' }}
        >
          {selected && (
            <CheckCircle2 className="w-3 h-3 text-white" strokeWidth={3} />
          )}
        </span>
      )}
      {!multiSelect && selected && (
        <CheckCircle2 className="w-3.5 h-3.5 text-accent shrink-0" />
      )}
    </button>
  );
}

function EmptyMsg({ text }: { text: string }) {
  return (
    <div
      className="bg-bg-muted border border-dashed border-border rounded-md text-ink-faint"
      style={{ padding: 12, fontSize: 11.5 }}
    >
      {text}
    </div>
  );
}
