import { useState } from 'react';
import { Pencil, Trash2, Check, X, Save, History, RotateCcw } from 'lucide-react';
import { MarkdownRenderer } from './MarkdownRenderer';
import {
  updateCard,
  deleteCard,
  listCardVersions,
  restoreCardVersion,
  type Card,
  type CardVersion,
} from '../services/api';
import { toast } from './Toast';
import { confirmDialog } from './ConfirmDialog';
import { Dialog, DialogContent } from './ui/dialog';

interface Props {
  card: Card;
  onChanged: () => void | Promise<void>;
}

/** Agent-written cards usually open with a heading that restates the card
 *  title ("Revenue Model" → "# Revenue Model & Pricing"). Rendering both
 *  wastes the top of every card, so drop the leading heading when it's
 *  effectively the same text. */
const normalizeHeading = (s: string) =>
  s.toLowerCase().replace(/[^a-z0-9]+/g, ' ').trim();

export function stripDupeHeading(title: string, md: string): string {
  const m = md.match(/^\s*#{1,2}\s+(.+?)\s*(?:\n|$)/);
  if (!m) return md;
  const heading = normalizeHeading(m[1]);
  const cardTitle = normalizeHeading(title);
  // Match when either contains the other — "Revenue Model" vs
  // "Revenue Model & Pricing" is a duplicate in practice.
  const dupe =
    heading === cardTitle ||
    heading.startsWith(cardTitle) ||
    cardTitle.startsWith(heading);
  return dupe ? md.slice(m[0].length) : md;
}

export function CardItem({ card, onChanged }: Props) {
  const [editing, setEditing] = useState(false);
  const [title, setTitle] = useState(card.title);
  const [content, setContent] = useState(card.content_md);
  const [saving, setSaving] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [versions, setVersions] = useState<CardVersion[]>([]);
  const [loadingHistory, setLoadingHistory] = useState(false);
  const [previewVersion, setPreviewVersion] = useState<CardVersion | null>(null);

  const closeHistory = () => {
    setShowHistory(false);
    setPreviewVersion(null);
  };

  const openHistory = async () => {
    setShowHistory(true);
    setLoadingHistory(true);
    try {
      const list = await listCardVersions(card.id);
      setVersions(list);
    } catch (e) {
      console.error(e);
      toast.error('Could not load history');
    } finally {
      setLoadingHistory(false);
    }
  };

  const restore = async (version: CardVersion) => {
    const ok = await confirmDialog({
      title: `Restore this version from ${new Date(version.snapshotted_at).toLocaleString()}?`,
    });
    if (!ok) return;
    try {
      await restoreCardVersion(card.id, version.id);
      setShowHistory(false);
      setPreviewVersion(null);
      await onChanged();
      toast.success('Card restored');
    } catch (e) {
      console.error(e);
      toast.error('Could not restore version');
    }
  };

  const startEdit = () => {
    setTitle(card.title);
    setContent(card.content_md);
    setEditing(true);
  };

  const cancelEdit = () => {
    setEditing(false);
  };

  const save = async () => {
    setSaving(true);
    try {
      await updateCard(card.id, { title, content });
      setEditing(false);
      await onChanged();
      toast.success('Card saved');
    } catch (e) {
      console.error(e);
      toast.error('Could not save card');
    } finally {
      setSaving(false);
    }
  };

  const remove = async () => {
    if (!(await confirmDialog({ title: `Delete "${card.title}"?`, destructive: true }))) return;
    try {
      await deleteCard(card.id);
      await onChanged();
      toast.success('Card deleted');
    } catch (e) {
      console.error(e);
      toast.error('Could not delete card');
    }
  };

  if (editing) {
    return (
      <div className="bg-bg-elev rounded-xl shadow-sm border-2 border-accent p-6">
        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="w-full text-lg font-semibold mb-3 px-3 py-2 bg-bg text-ink border border-border rounded-lg outline-none focus:ring-2 focus:ring-accent focus:border-transparent"
          placeholder="Card title"
        />
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          rows={Math.min(Math.max(content.split('\n').length + 2, 8), 30)}
          className="w-full px-3 py-2 bg-bg text-ink border border-border rounded-lg font-mono text-sm outline-none focus:ring-2 focus:ring-accent focus:border-transparent"
          placeholder="Markdown content"
        />
        <div className="flex gap-2 mt-3 justify-end">
          <button
            onClick={cancelEdit}
            disabled={saving}
            className="flex items-center gap-1 px-3 py-1.5 border border-border rounded-lg hover:bg-bg-muted text-ink-muted text-sm transition-colors"
          >
            <X className="w-4 h-4" /> Cancel
          </button>
          <button
            onClick={save}
            disabled={saving || !title.trim()}
            className="flex items-center gap-1 px-3 py-1.5 bg-ink text-bg rounded-lg hover:opacity-90 text-sm disabled:opacity-50 transition-opacity"
          >
            {saving ? <Check className="w-4 h-4 animate-pulse" /> : <Save className="w-4 h-4" />}
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    );
  }

  return (
    <>
      <div className="group bg-bg-elev rounded-xl shadow-sm border border-border p-6 relative transition-shadow hover:shadow-md">
        <div className="flex items-start justify-between gap-3 mb-4 pb-2 border-b border-border">
          {/* The card title is metadata, not a heading — the markdown owns
              the document hierarchy. As a peer-sized h3 it collided with
              markdown h3s and duplicated the leading h1. */}
          <h3 className="tracking-widest-em text-[10px] font-semibold text-ink-faint flex-1 pt-1">
            {card.title}
          </h3>
          {/* Quiet but present: opacity-0 until hover made these invisible
              in screenshots and unreachable on touch. */}
          <div className="flex items-center gap-1 opacity-40 group-hover:opacity-100 focus-within:opacity-100 transition-opacity">
            <button
              onClick={openHistory}
              className="p-1.5 text-ink-faint hover:text-accent hover:bg-accent-soft rounded transition-colors"
              title="Version history"
            >
              <History className="w-4 h-4" />
            </button>
            <button
              onClick={startEdit}
              className="p-1.5 text-ink-faint hover:text-ink hover:bg-bg-muted rounded transition-colors"
              title="Edit card"
            >
              <Pencil className="w-4 h-4" />
            </button>
            <button
              onClick={remove}
              className="p-1.5 text-ink-faint hover:text-danger hover:bg-danger-soft rounded transition-colors"
              title="Delete card"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        </div>
        <MarkdownRenderer
          content={stripDupeHeading(card.title, card.content_md)}
          className={`max-w-none ${card.layout === 'full' || !card.layout ? 'markdown-measure' : ''}`}
        />
      </div>

      <Dialog
        open={showHistory}
        onOpenChange={(open) => {
          if (!open) closeHistory();
        }}
      >
        <DialogContent
          hideClose
          className="max-w-4xl max-h-[80vh] p-0 flex flex-col overflow-hidden gap-0"
        >
          <div className="flex items-center justify-between p-4 border-b border-border">
            <h2 className="text-lg font-semibold flex items-center gap-2 text-ink">
              <History className="w-5 h-5 text-ink-subtle" /> Version history — {card.title}
            </h2>
            <button
              onClick={closeHistory}
              className="p-1 hover:bg-bg-muted rounded text-ink-muted transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
          <div className="flex-1 overflow-hidden flex min-h-0">
              <div className="w-64 border-r border-border overflow-y-auto flex-shrink-0">
                {loadingHistory ? (
                  <div className="p-4 text-sm text-ink-subtle">Loading…</div>
                ) : versions.length === 0 ? (
                  <div className="p-4 text-sm text-ink-subtle">No previous versions</div>
                ) : (
                  versions.map((v) => (
                    <button
                      key={v.id}
                      onClick={() => setPreviewVersion(v)}
                      className={`w-full text-left p-3 border-b border-border hover:bg-bg-subtle transition-colors ${
                        previewVersion?.id === v.id ? 'bg-accent-soft' : ''
                      }`}
                    >
                      <div className="text-sm font-medium truncate text-ink">{v.title}</div>
                      <div className="text-xs text-ink-subtle mt-1">
                        {new Date(v.snapshotted_at).toLocaleString()}
                      </div>
                      <div className="text-xs text-ink-faint mt-0.5">by {v.agent_name}</div>
                    </button>
                  ))
                )}
              </div>
              <div className="flex-1 overflow-y-auto p-6">
                {previewVersion ? (
                  <>
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="font-semibold text-ink">{previewVersion.title}</h3>
                      <button
                        onClick={() => restore(previewVersion)}
                        className="flex items-center gap-1 px-3 py-1.5 bg-ink text-bg rounded-lg hover:opacity-90 text-sm transition-opacity"
                      >
                        <RotateCcw className="w-4 h-4" /> Restore this version
                      </button>
                    </div>
                    <MarkdownRenderer content={previewVersion.content_md} />
                  </>
                ) : (
                  <div className="text-ink-faint text-center mt-20">
                    Select a version to preview
                  </div>
                )}
              </div>
            </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
