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

interface Props {
  card: Card;
  onChanged: () => void | Promise<void>;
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
    if (!confirm(`Restore this version from ${new Date(version.snapshotted_at).toLocaleString()}?`)) return;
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
    if (!confirm(`Delete "${card.title}"?`)) return;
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
      <div className="bg-white rounded-xl shadow-sm border-2 border-primary/40 p-6">
        <input
          type="text"
          value={title}
          onChange={(e) => setTitle(e.target.value)}
          className="w-full text-lg font-semibold mb-3 px-3 py-2 border rounded-lg focus:ring-2 focus:ring-primary focus:border-transparent"
          placeholder="Card title"
        />
        <textarea
          value={content}
          onChange={(e) => setContent(e.target.value)}
          rows={Math.min(Math.max(content.split('\n').length + 2, 8), 30)}
          className="w-full px-3 py-2 border rounded-lg font-mono text-sm focus:ring-2 focus:ring-primary focus:border-transparent"
          placeholder="Markdown content"
        />
        <div className="flex gap-2 mt-3 justify-end">
          <button
            onClick={cancelEdit}
            disabled={saving}
            className="flex items-center gap-1 px-3 py-1.5 border rounded-lg hover:bg-gray-50 text-sm"
          >
            <X className="w-4 h-4" /> Cancel
          </button>
          <button
            onClick={save}
            disabled={saving || !title.trim()}
            className="flex items-center gap-1 px-3 py-1.5 bg-primary text-white rounded-lg hover:bg-primary/90 text-sm disabled:opacity-50"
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
      <div className="group bg-white rounded-xl shadow-sm border p-6 relative">
        <div className="flex items-start justify-between gap-3 mb-4">
          <h3 className="text-lg font-semibold flex-1">{card.title}</h3>
          <div className="flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
            <button
              onClick={openHistory}
              className="p-1.5 text-gray-400 hover:text-purple-500 hover:bg-purple-50 rounded"
              title="Version history"
            >
              <History className="w-4 h-4" />
            </button>
            <button
              onClick={startEdit}
              className="p-1.5 text-gray-400 hover:text-blue-500 hover:bg-blue-50 rounded"
              title="Edit card"
            >
              <Pencil className="w-4 h-4" />
            </button>
            <button
              onClick={remove}
              className="p-1.5 text-gray-400 hover:text-red-500 hover:bg-red-50 rounded"
              title="Delete card"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          </div>
        </div>
        <MarkdownRenderer content={card.content_md} className="max-w-none" />
      </div>

      {showHistory && (
        <div
          className="fixed inset-0 bg-black/50 flex items-center justify-center z-50"
          onClick={() => {
            setShowHistory(false);
            setPreviewVersion(null);
          }}
        >
          <div
            className="bg-white rounded-xl w-full max-w-4xl max-h-[80vh] overflow-hidden flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between p-4 border-b">
              <h2 className="text-lg font-semibold flex items-center gap-2">
                <History className="w-5 h-5" /> Version history — {card.title}
              </h2>
              <button
                onClick={() => {
                  setShowHistory(false);
                  setPreviewVersion(null);
                }}
                className="p-1 hover:bg-gray-100 rounded"
              >
                <X className="w-5 h-5" />
              </button>
            </div>
            <div className="flex-1 overflow-hidden flex min-h-0">
              <div className="w-64 border-r overflow-y-auto flex-shrink-0">
                {loadingHistory ? (
                  <div className="p-4 text-sm text-gray-500">Loading…</div>
                ) : versions.length === 0 ? (
                  <div className="p-4 text-sm text-gray-500">No previous versions</div>
                ) : (
                  versions.map((v) => (
                    <button
                      key={v.id}
                      onClick={() => setPreviewVersion(v)}
                      className={`w-full text-left p-3 border-b hover:bg-gray-50 ${
                        previewVersion?.id === v.id ? 'bg-primary/5' : ''
                      }`}
                    >
                      <div className="text-sm font-medium truncate">{v.title}</div>
                      <div className="text-xs text-gray-500 mt-1">
                        {new Date(v.snapshotted_at).toLocaleString()}
                      </div>
                      <div className="text-xs text-gray-400 mt-0.5">by {v.agent_name}</div>
                    </button>
                  ))
                )}
              </div>
              <div className="flex-1 overflow-y-auto p-6">
                {previewVersion ? (
                  <>
                    <div className="flex items-center justify-between mb-4">
                      <h3 className="font-semibold">{previewVersion.title}</h3>
                      <button
                        onClick={() => restore(previewVersion)}
                        className="flex items-center gap-1 px-3 py-1.5 bg-primary text-white rounded-lg hover:bg-primary/90 text-sm"
                      >
                        <RotateCcw className="w-4 h-4" /> Restore this version
                      </button>
                    </div>
                    <MarkdownRenderer content={previewVersion.content_md} />
                  </>
                ) : (
                  <div className="text-gray-400 text-center mt-20">
                    Select a version to preview
                  </div>
                )}
              </div>
            </div>
          </div>
        </div>
      )}
    </>
  );
}
