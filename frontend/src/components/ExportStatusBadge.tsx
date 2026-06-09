/**
 * Compact pill for the BP Investor Pack export — designed to sit inside
 * the workspace's slim 48px Linear chrome.
 *
 * States (single-line, ~26px height, color-coded by tier):
 *   - in-progress  → animated spinner + step text + thin progress bar
 *   - failed       → red dot + "Export failed"
 *   - never run    → muted "No pack"
 *   - stale        → amber "Pack · 3d (stale)" — BP changed since export
 *   - up-to-date   → emerald "Pack · 3d"
 *
 * Long-form context (last folder, full timestamp, error detail) lives
 * in the native title tooltip so the chrome stays compact.
 */

import { useEffect, useState } from 'react';
import {
  AlertCircle,
  FileCheck2,
  FileWarning,
  FolderOpen,
  Loader2,
  PackageOpen,
} from 'lucide-react';
import type { ExportStatus, ExportStatusPayload } from '../hooks/useWebSocket';
import { getLastExport } from '../services/api';

interface Props {
  bpId: string;
  liveStatus: ExportStatusPayload | null;
  onOpenFolder?: (folderPath: string) => void;
  /** Bumps whenever the BP is modified (used to re-fetch). */
  refreshToken?: number;
}

const IN_PROGRESS: ExportStatus[] = [
  'started',
  'excel_running',
  'excel_done',
  'word_running',
  'word_done',
  'pdf_running',
  'pdf_done',
];

function fmtRelative(iso: string | null): string {
  if (!iso) return '';
  const then = new Date(iso).getTime();
  const delta = Math.max(0, Date.now() - then);
  const m = Math.floor(delta / 60_000);
  if (m < 1) return 'just now';
  if (m < 60) return `${m}m`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h}h`;
  const d = Math.floor(h / 24);
  return `${d}d`;
}

function fmtAbsolute(iso: string | null): string {
  if (!iso) return '';
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export function ExportStatusBadge({
  bpId,
  liveStatus,
  onOpenFolder,
  refreshToken,
}: Props) {
  const [lastExportAt, setLastExportAt] = useState<string | null>(null);
  const [lastFolder, setLastFolder] = useState<string | null>(null);
  const [bpUpdatedAt, setBpUpdatedAt] = useState<string | null>(null);

  useEffect(() => {
    if (!bpId) return;
    let alive = true;
    getLastExport(bpId)
      .then((info) => {
        if (!alive) return;
        setLastExportAt(info.last_export_at);
        setLastFolder(info.last_export_folder);
        setBpUpdatedAt(info.updated_at);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [bpId, refreshToken]);

  useEffect(() => {
    if (liveStatus?.status === 'complete') {
      getLastExport(bpId)
        .then((info) => {
          setLastExportAt(info.last_export_at);
          setLastFolder(info.last_export_folder);
        })
        .catch(() => {});
    }
  }, [liveStatus?.status, bpId]);

  const inProgress = liveStatus !== null && IN_PROGRESS.includes(liveStatus.status);
  const failed = liveStatus?.status === 'failed';

  // ── In-progress: spinner + step + thin progress bar
  if (inProgress) {
    const pct = liveStatus!.progress ?? 0;
    return (
      <div
        className="relative inline-flex items-center gap-1.5 rounded-sm border bg-info-soft text-info"
        style={{
          height: 26,
          padding: '0 8px',
          fontSize: 11.5,
          fontWeight: 500,
          maxWidth: 220,
          borderColor: 'color-mix(in oklab, var(--c-info) 25%, transparent)',
        }}
        title={`${liveStatus!.step ?? 'Generating…'} · ${pct}%`}
      >
        <Loader2 className="w-3 h-3 animate-spin shrink-0" />
        <span className="truncate">
          {liveStatus!.step ?? 'Generating…'}
        </span>
        <span className="font-mono text-[10px] shrink-0">{pct}%</span>
        <span
          className="absolute bottom-0 left-0 h-[2px] bg-info transition-all duration-300"
          style={{ width: `${pct}%` }}
          aria-hidden
        />
      </div>
    );
  }

  // ── Failed
  if (failed) {
    return (
      <div
        className="inline-flex items-center gap-1.5 rounded-sm border border-danger/30 bg-danger-soft text-danger"
        style={{ height: 26, padding: '0 8px', fontSize: 11.5, fontWeight: 500 }}
        title={liveStatus!.error ?? 'Unknown error'}
      >
        <AlertCircle className="w-3 h-3 shrink-0" />
        <span>Export failed</span>
      </div>
    );
  }

  // ── Never exported
  if (!lastExportAt) {
    return (
      <div
        className="inline-flex items-center gap-1.5 rounded-sm border border-border bg-bg-muted text-ink-faint"
        style={{ height: 26, padding: '0 8px', fontSize: 11.5 }}
        title="No investor pack generated for this BP yet."
      >
        <PackageOpen className="w-3 h-3 shrink-0" />
        <span>No pack</span>
      </div>
    );
  }

  const relative = fmtRelative(lastExportAt);
  const absolute = fmtAbsolute(lastExportAt);

  // ── Stale (BP modified since last export)
  const stale = Boolean(
    bpUpdatedAt && lastExportAt && new Date(bpUpdatedAt) > new Date(lastExportAt),
  );
  if (stale) {
    return (
      <Pill
        tone="warn"
        icon={<FileWarning className="w-3 h-3" />}
        title={`BP changed since last export · last generated ${absolute}`}
        folder={lastFolder}
        onOpenFolder={onOpenFolder}
      >
        Pack <span className="font-mono">·</span> {relative} <span className="opacity-70">stale</span>
      </Pill>
    );
  }

  // ── Up to date
  return (
    <Pill
      tone="success"
      icon={<FileCheck2 className="w-3 h-3" />}
      title={`Investor pack up to date · generated ${absolute}`}
      folder={lastFolder}
      onOpenFolder={onOpenFolder}
    >
      Pack <span className="font-mono">·</span> {relative}
    </Pill>
  );
}

// ─── shared pill shape ────────────────────────────────────────────────

function Pill({
  tone,
  icon,
  title,
  children,
  folder,
  onOpenFolder,
}: {
  tone: 'success' | 'warn';
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
  folder: string | null;
  onOpenFolder?: (path: string) => void;
}) {
  // Tone → tailwind classes. Both pills are slim, single-line,
  // optional small folder-open button glued to the right edge.
  const toneClasses =
    tone === 'success'
      ? 'border-success/30 bg-success-soft text-success'
      : 'border-warn/30 bg-warn-soft text-warn';
  const hoverClasses =
    tone === 'success' ? 'hover:bg-success/10' : 'hover:bg-warn/10';
  return (
    <div
      className={`inline-flex items-stretch rounded-sm border ${toneClasses} overflow-hidden`}
      style={{ height: 26, fontSize: 11.5, fontWeight: 500 }}
      title={title}
    >
      <div
        className="inline-flex items-center gap-1.5"
        style={{ padding: '0 8px' }}
      >
        <span className="shrink-0">{icon}</span>
        <span>{children}</span>
      </div>
      {folder && onOpenFolder && (
        <button
          type="button"
          onClick={() => onOpenFolder(folder)}
          className={`inline-flex items-center justify-center border-l border-current/15 transition-colors ${hoverClasses}`}
          style={{ width: 22 }}
          title="Open last export folder"
          aria-label="Open last export folder"
        >
          <FolderOpen className="w-3 h-3" />
        </button>
      )}
    </div>
  );
}
