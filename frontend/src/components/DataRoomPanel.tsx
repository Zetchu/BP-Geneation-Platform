/**
 * Data Room Panel — file browser with upload/download/folder management.
 *
 * Renders a navigable file tree for a business plan's data room.
 * Users can:
 *  - Upload files (drag-drop via the Dropzone strip, or click to browse)
 *  - Create folders and navigate them
 *  - Download / rename / delete files
 *  - Read each file's AI summary (LLM-generated on upload) in the detail rail
 */

import { useEffect, useState, useCallback } from 'react';
import {
  Folder, FolderPlus, FileText, File as FileIcon, FileSpreadsheet,
  FileImage, Trash2, Download, ChevronRight, ChevronLeft, Loader2,
  Bot, User, Pencil, Sparkles, AlertTriangle,
} from 'lucide-react';
import {
  listDataRoom, uploadFile, createFolder, deleteFile, deleteFolder,
  renameFile, renameFolder, downloadUrl,
  type DataRoomListing, type DataRoomFile,
} from '../services/dataRoomApi';
import { toast } from './Toast';
import { confirmDialog } from './ConfirmDialog';
import { MarkdownRenderer } from './MarkdownRenderer';
import { Badge } from './ui/badge';
import { Button } from './ui/button';
import { Dropzone } from './ui/dropzone';
import {
  Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle,
} from './ui/dialog';

interface Props {
  bpId: string;
  /** Deep-link target (e.g. "/Exports/2026-07-06_10-00" from the export
   *  badge). The token is a per-click nonce: re-clicking the same folder
   *  re-navigates, and stale links aren't re-consumed on plain visits. */
  deepLink?: { path: string; token: number };
}

// Matches what the doc-extraction pipeline can actually read (see
// backend/app/skills/doc_extraction_skill.py) — anything else won't get
// an AI summary, so we reject it client-side instead of uploading junk.
const ALLOWED_EXTENSIONS = [
  'pdf', 'docx', 'doc', 'xlsx', 'xls', 'pptx', 'ppt',
  'png', 'jpg', 'jpeg', 'txt', 'md', 'json', 'csv',
];
const MAX_FILE_SIZE = 25 * 1024 * 1024; // 25MB
const ACCEPT_ATTR = ALLOWED_EXTENSIONS.map((e) => `.${e}`).join(',');

function validateFile(file: File): string | null {
  const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
  if (!ALLOWED_EXTENSIONS.includes(ext)) {
    return `${file.name}: unsupported file type (.${ext || 'none'})`;
  }
  if (file.size > MAX_FILE_SIZE) {
    return `${file.name}: too large (${(file.size / (1024 * 1024)).toFixed(1)}MB, max 25MB)`;
  }
  return null;
}

/** Map an extension to a file-kind icon. */
function kindIcon(ext: string) {
  const e = (ext || '').toLowerCase();
  if (['xlsx', 'xls', 'csv'].includes(e)) return FileSpreadsheet;
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg'].includes(e)) return FileImage;
  if (['pdf', 'docx', 'doc', 'pptx', 'md', 'txt'].includes(e)) return FileText;
  return FileIcon;
}

export function DataRoomPanel({ bpId, deepLink }: Props) {
  const [currentPath, setCurrentPath] = useState<string>(deepLink?.path || '/');
  const [listing, setListing] = useState<DataRoomListing | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [showNewFolder, setShowNewFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState('');
  const [selectedFile, setSelectedFile] = useState<DataRoomFile | null>(null);
  const [renameTarget, setRenameTarget] = useState<{ kind: 'file' | 'folder'; path: string; current: string } | null>(null);
  const [renameValue, setRenameValue] = useState('');

  const refresh = useCallback(async () => {
    if (!bpId) return;
    setLoading(true);
    setError(null);
    try {
      const data = await listDataRoom(bpId, currentPath);
      setListing(data);
    } catch (e: any) {
      setError(e?.response?.data?.detail || e?.message || 'Failed to load');
    } finally {
      setLoading(false);
    }
  }, [bpId, currentPath]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  // Follow deep-links — keyed on the token so the SAME path re-navigates on
  // a fresh badge click, and user browsing isn't fought over.
  useEffect(() => {
    if (deepLink) setCurrentPath(deepLink.path);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [deepLink?.token]);

  // Keep the detail rail honest across refreshes: re-derive the selected file
  // from the fresh listing (rename updates name/path; delete clears it).
  useEffect(() => {
    if (!listing) return;
    setSelectedFile((prev) =>
      prev ? listing.files.find((f) => f.id === prev.id) ?? null : null
    );
  }, [listing]);

  const uploadFiles = async (files: File[]) => {
    if (!files.length) return;

    const rejected: string[] = [];
    const accepted: File[] = [];
    for (const file of files) {
      const reason = validateFile(file);
      if (reason) rejected.push(reason);
      else accepted.push(file);
    }
    if (rejected.length) {
      rejected.forEach((msg) => toast.error(msg));
    }
    if (!accepted.length) return;

    setUploading(true);
    setError(null);
    try {
      for (const file of accepted) {
        await uploadFile(bpId, file, currentPath, 'user');
      }
      await refresh();
      toast.success(accepted.length === 1 ? `Uploaded ${accepted[0].name}` : `Uploaded ${accepted.length} files`);
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Upload failed';
      setError(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  };

  const handleCreateFolder = async () => {
    if (!newFolderName.trim()) return;
    try {
      await createFolder(bpId, newFolderName.trim(), currentPath);
      setNewFolderName('');
      setShowNewFolder(false);
      await refresh();
      toast.success('Folder created');
    } catch (err: any) {
      const msg = err?.response?.data?.detail || err?.message || 'Failed to create folder';
      setError(msg);
      toast.error(msg);
    }
  };

  const handleDeleteFile = async (path: string) => {
    if (!(await confirmDialog({ title: `Delete ${path}?`, destructive: true }))) return;
    try {
      await deleteFile(bpId, path);
      if (selectedFile?.path === path) setSelectedFile(null);
      await refresh();
      toast.success('File deleted');
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Delete failed';
      setError(msg);
      toast.error(msg);
    }
  };

  const handleDeleteFolder = async (path: string) => {
    if (!(await confirmDialog({ title: `Delete folder ${path} and all its contents?`, destructive: true }))) return;
    try {
      await deleteFolder(bpId, path);
      await refresh();
      toast.success('Folder deleted');
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Delete failed';
      setError(msg);
      toast.error(msg);
    }
  };

  const handleRename = async () => {
    if (!renameTarget || !renameValue.trim()) return;
    try {
      if (renameTarget.kind === 'file') {
        await renameFile(bpId, renameTarget.path, renameValue.trim());
      } else {
        await renameFolder(bpId, renameTarget.path, renameValue.trim());
      }
      setRenameTarget(null);
      setRenameValue('');
      await refresh();
      toast.success('Renamed');
    } catch (err: any) {
      const msg = err?.response?.data?.detail || 'Rename failed';
      setError(msg);
      toast.error(msg);
    }
  };

  const goUp = () => {
    if (currentPath === '/') return;
    const parts = currentPath.split('/').filter(Boolean);
    parts.pop();
    setCurrentPath(parts.length === 0 ? '/' : '/' + parts.join('/'));
    setSelectedFile(null);
  };

  const enterFolder = (path: string) => {
    setCurrentPath(path);
    setSelectedFile(null);
  };

  const formatBytes = (b: number) => {
    if (b < 1024) return `${b} B`;
    if (b < 1024 * 1024) return `${(b / 1024).toFixed(1)} KB`;
    return `${(b / 1024 / 1024).toFixed(1)} MB`;
  };

  const isEmpty =
    !loading && listing && listing.folders.length === 0 && listing.files.length === 0;

  return (
    <div className="relative flex flex-col h-full bg-bg">
      {/* Header */}
      <div className="px-4 py-3 border-b border-border bg-bg-subtle flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Folder className="w-5 h-5 text-accent" />
          <h2 className="font-semibold text-ink">Data Room</h2>
          <span className="text-xs text-ink-faint hidden md:inline">
            — everything the agent grounds your plan in
          </span>
        </div>
        <Button variant="outline" size="sm" onClick={() => setShowNewFolder(true)}>
          <FolderPlus className="w-4 h-4" /> Folder
        </Button>
      </div>

      {/* Path navigator */}
      <div className="px-4 py-2 border-b border-border bg-bg-subtle flex items-center gap-2 text-sm text-ink-muted">
        {currentPath !== '/' && (
          <button onClick={goUp} className="p-1 hover:bg-bg-muted rounded" title="Up one level">
            <ChevronLeft className="w-4 h-4" />
          </button>
        )}
        <span className="font-mono text-xs text-ink-subtle">{currentPath}</span>
      </div>

      {/* New folder form */}
      {showNewFolder && (
        <div className="px-4 py-2 border-b border-border bg-accent-soft flex gap-2">
          <input
            type="text"
            value={newFolderName}
            onChange={(e) => setNewFolderName(e.target.value)}
            placeholder="Folder name"
            className="flex-1 px-2 py-1 text-sm bg-bg text-ink border border-border rounded outline-none focus:ring-2 focus:ring-accent"
            autoFocus
            onKeyDown={(e) => {
              if (e.key === 'Enter') handleCreateFolder();
              if (e.key === 'Escape') { setShowNewFolder(false); setNewFolderName(''); }
            }}
          />
          <Button size="sm" onClick={handleCreateFolder}>Create</Button>
          <Button size="sm" variant="ghost" onClick={() => { setShowNewFolder(false); setNewFolderName(''); }}>
            Cancel
          </Button>
        </div>
      )}

      {/* Error */}
      {error && (
        <div className="px-4 py-2 bg-danger-soft text-danger text-sm border-b border-border">
          {error}
          <button onClick={() => setError(null)} className="ml-2 underline">dismiss</button>
        </div>
      )}

      {/* Body */}
      <div className="flex flex-1 overflow-hidden">
        {/* File list */}
        <div className="flex-1 overflow-y-auto p-3">
          {/* Drag-drop upload strip (grows into the empty state) */}
          <Dropzone
            onFiles={uploadFiles}
            accept={ACCEPT_ATTR}
            multiple
            disabled={uploading}
            hint={
              isEmpty
                ? 'Drop your pitch deck, financials, market research… or click to browse'
                : 'Drop files here, or click to browse'
            }
            className={isEmpty ? 'py-14 mb-2' : 'py-3 mb-3'}
          />

          {loading && (
            <div className="flex items-center justify-center py-8 text-ink-subtle">
              <Loader2 className="w-5 h-5 animate-spin mr-2" /> Loading...
            </div>
          )}

          {!loading && listing && (
            <div className="space-y-1">
              {/* Folders first */}
              {listing.folders.map((f) => (
                <div
                  key={f.id}
                  className="flex items-center gap-2 px-2 py-2 hover:bg-bg-subtle rounded cursor-pointer group"
                  onClick={() => enterFolder(f.path)}
                >
                  <Folder className="w-4 h-4 text-accent" />
                  <span className="flex-1 text-sm text-ink">{f.name}</span>
                  <ChevronRight className="w-4 h-4 text-ink-faint" />
                  <button
                    onClick={(e) => { e.stopPropagation(); setRenameTarget({ kind: 'folder', path: f.path, current: f.name }); setRenameValue(f.name); }}
                    className="opacity-0 group-hover:opacity-100 p-1 text-ink-subtle hover:text-accent"
                    title="Rename"
                  >
                    <Pencil className="w-3 h-3" />
                  </button>
                  <button
                    onClick={(e) => { e.stopPropagation(); handleDeleteFolder(f.path); }}
                    className="opacity-0 group-hover:opacity-100 p-1 text-ink-subtle hover:text-danger"
                    title="Delete folder"
                  >
                    <Trash2 className="w-3 h-3" />
                  </button>
                </div>
              ))}

              {/* Then files — type-aware icon, ext badge, provenance badge */}
              {listing.files.map((f) => {
                const Icon = kindIcon(f.file_type);
                return (
                  <div
                    key={f.id}
                    className={`flex items-center gap-2 px-2 py-2 rounded cursor-pointer group ${
                      selectedFile?.id === f.id ? 'bg-accent-soft' : 'hover:bg-bg-subtle'
                    }`}
                    onClick={() => setSelectedFile(f)}
                  >
                    <Icon className="w-4 h-4 text-ink-muted shrink-0" />
                    <span className="flex-1 text-sm text-ink truncate">{f.name}</span>
                    {f.extraction_status === 'pending' && (
                      <Loader2 className="w-3 h-3 animate-spin text-ink-faint" aria-label="Analyzing…" />
                    )}
                    {f.extraction_status === 'failed' && (
                      <AlertTriangle className="w-3 h-3 text-warn" aria-label="Analysis failed" />
                    )}
                    <Badge variant="neutral" className="hidden sm:inline-flex uppercase">
                      {f.file_type}
                    </Badge>
                    <span className="text-xs text-ink-subtle w-16 text-right hidden md:inline">
                      {formatBytes(f.file_size || 0)}
                    </span>
                    <Badge
                      variant={f.source === 'agent_generated' ? 'accent' : 'neutral'}
                      title={f.source === 'agent_generated' ? 'Generated by the agent' : 'Uploaded by you'}
                    >
                      {f.source === 'agent_generated' ? (
                        <span className="inline-flex items-center gap-1"><Bot className="w-3 h-3" /> Agent</span>
                      ) : (
                        <span className="inline-flex items-center gap-1"><User className="w-3 h-3" /> You</span>
                      )}
                    </Badge>
                    <a
                      href={downloadUrl(bpId, f.path)}
                      onClick={(e) => e.stopPropagation()}
                      className="opacity-0 group-hover:opacity-100 p-1 text-ink-subtle hover:text-accent"
                      title="Download"
                      download
                    >
                      <Download className="w-3 h-3" />
                    </a>
                    <button
                      onClick={(e) => { e.stopPropagation(); setRenameTarget({ kind: 'file', path: f.path, current: f.name }); setRenameValue(f.name); }}
                      className="opacity-0 group-hover:opacity-100 p-1 text-ink-subtle hover:text-accent"
                      title="Rename"
                    >
                      <Pencil className="w-3 h-3" />
                    </button>
                    <button
                      onClick={(e) => { e.stopPropagation(); handleDeleteFile(f.path); }}
                      className="opacity-0 group-hover:opacity-100 p-1 text-ink-subtle hover:text-danger"
                      title="Delete"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        {/* File details / AI summary rail */}
        {selectedFile && (
          <div className="w-96 border-l border-border bg-bg-subtle p-4 overflow-y-auto">
            <div className="flex items-center gap-2 mb-3">
              {(() => { const Icon = kindIcon(selectedFile.file_type); return <Icon className="w-5 h-5 text-ink-muted" />; })()}
              <h3 className="font-semibold text-sm flex-1 text-ink truncate">{selectedFile.name}</h3>
              <button
                onClick={() => setSelectedFile(null)}
                className="text-ink-faint hover:text-ink-muted text-xs"
                aria-label="Close details"
              >
                ✕
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-1.5 mb-3">
              <Badge variant="neutral" className="uppercase">{selectedFile.file_type}</Badge>
              <Badge variant="neutral">{formatBytes(selectedFile.file_size || 0)}</Badge>
              <Badge variant={selectedFile.source === 'agent_generated' ? 'accent' : 'neutral'}>
                {selectedFile.source === 'agent_generated' ? 'Agent-generated' : 'Uploaded by you'}
              </Badge>
              {selectedFile.extraction_status === 'extracted' && (
                <Badge variant="success">Analyzed</Badge>
              )}
              {selectedFile.extraction_status === 'pending' && (
                <Badge variant="warn">Analyzing…</Badge>
              )}
              {selectedFile.extraction_status === 'failed' && (
                <Badge variant="danger">Analysis failed</Badge>
              )}
            </div>

            <Button variant="accent" size="sm" asChild className="mb-4">
              <a href={downloadUrl(bpId, selectedFile.path)} download>
                <Download className="w-3.5 h-3.5" /> Download
              </a>
            </Button>

            {selectedFile.summary && (
              <div className="rounded-lg border border-border bg-bg-elev p-3">
                <h4 className="flex items-center gap-1.5 text-[10px] font-semibold text-ink-subtle mb-2 uppercase tracking-widest-em">
                  <Sparkles className="w-3 h-3 text-accent" /> AI summary
                </h4>
                <MarkdownRenderer content={selectedFile.summary} className="text-sm" />
              </div>
            )}
          </div>
        )}
      </div>

      {/* Rename dialog */}
      <Dialog open={renameTarget !== null} onOpenChange={(open) => { if (!open) setRenameTarget(null); }}>
        <DialogContent className="max-w-md">
          <DialogHeader>
            <DialogTitle>Rename {renameTarget?.kind}</DialogTitle>
          </DialogHeader>
          <input
            type="text"
            value={renameValue}
            onChange={(e) => setRenameValue(e.target.value)}
            className="w-full px-3 py-2 bg-bg text-ink border border-border rounded outline-none focus:ring-2 focus:ring-accent"
            autoFocus
            onKeyDown={(e) => { if (e.key === 'Enter') handleRename(); }}
          />
          <DialogFooter>
            <Button variant="ghost" onClick={() => setRenameTarget(null)}>Cancel</Button>
            <Button onClick={handleRename}>Rename</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Upload progress overlay — bounded by the relative root */}
      {uploading && (
        <div className="absolute inset-0 bg-bg/80 flex items-center justify-center z-10">
          <div className="flex items-center gap-2 text-ink-muted">
            <Loader2 className="w-5 h-5 animate-spin" /> Uploading…
          </div>
        </div>
      )}
    </div>
  );
}
