/**
 * CardDiffView — review an agent change as *prose*, not source.
 *
 * This is a business plan, not code, so the default view renders the markdown
 * (headings, lists, tables) and tints whole blocks green for added and red for
 * removed. A raw line-by-line source diff is still one click away for anyone
 * who wants to see exact markdown.
 *
 * Two refinements that matter for prose specifically:
 *   - when a paragraph is *rewritten* the block diff would show the old and
 *     new versions as two unrelated walls of colour, so paired removals and
 *     additions get a word-level inline diff instead
 *   - long unchanged stretches collapse, because an agent edit is usually a
 *     few paragraphs inside a card that runs to thousands of characters
 */

import { useMemo, useState } from 'react';
import { diffArrays, diffLines, diffWords } from 'diff';
import { MarkdownRenderer } from './MarkdownRenderer';

interface Props {
  /** Pre-change content. `null` means the agent created the card. */
  baseline: string | null;
  current: string;
  /** Blocks of unchanged context kept either side of a change. */
  context?: number;
}

type Mode = 'prose' | 'source';

/**
 * Split markdown into reviewable blocks on blank lines, keeping fenced code
 * and contiguous table rows together so a block always renders as valid
 * markdown on its own.
 */
function splitBlocks(md: string): string[] {
  const lines = md.split('\n');
  const blocks: string[] = [];
  let buf: string[] = [];
  let inFence = false;

  const flush = () => {
    const text = buf.join('\n').trim();
    if (text) blocks.push(text);
    buf = [];
  };

  for (const line of lines) {
    if (/^\s*```/.test(line)) {
      inFence = !inFence;
      buf.push(line);
      if (!inFence) flush();
      continue;
    }
    if (inFence) {
      buf.push(line);
      continue;
    }
    if (line.trim() === '') {
      flush();
      continue;
    }
    buf.push(line);
  }
  flush();
  return blocks;
}

/** A block that is plain prose — safe to word-diff and show inline. */
function isPlainParagraph(block: string): boolean {
  return !/^\s*(#{1,6}\s|[-*+]\s|\d+\.\s|>|\||```)/.test(block) &&
    !block.includes('\n|');
}

/** Emphasis markers read as noise once the text is being shown as prose. */
function stripInlineMarkers(s: string): string {
  return s
    .replace(/\*\*(.+?)\*\*/g, '$1')
    .replace(/(^|\W)_(.+?)_(\W|$)/g, '$1$2$3')
    .replace(/`(.+?)`/g, '$1');
}

type Row =
  | { kind: 'add' | 'del' | 'ctx'; text: string }
  | { kind: 'mod'; before: string; after: string }
  | { kind: 'skip'; count: number };

function buildRows(
  baseline: string | null,
  current: string,
  context: number,
): Row[] {
  if (baseline === null) {
    return splitBlocks(current).map((text) => ({ kind: 'add' as const, text }));
  }

  const parts = diffArrays(splitBlocks(baseline), splitBlocks(current));
  const rows: Row[] = [];

  for (let i = 0; i < parts.length; i++) {
    const part = parts[i];
    const blocks = part.value as string[];

    if (part.removed) {
      const next = parts[i + 1];
      // A removal immediately followed by an addition of the same shape is a
      // rewrite, not a delete-then-insert — pair them so the reader sees the
      // words that actually changed.
      if (next?.added) {
        const after = next.value as string[];
        const pairs = Math.min(blocks.length, after.length);
        for (let k = 0; k < pairs; k++) {
          if (isPlainParagraph(blocks[k]) && isPlainParagraph(after[k])) {
            rows.push({ kind: 'mod', before: blocks[k], after: after[k] });
          } else {
            rows.push({ kind: 'del', text: blocks[k] });
            rows.push({ kind: 'add', text: after[k] });
          }
        }
        blocks.slice(pairs).forEach((t) => rows.push({ kind: 'del', text: t }));
        after.slice(pairs).forEach((t) => rows.push({ kind: 'add', text: t }));
        i++; // consumed the paired addition
        continue;
      }
      blocks.forEach((text) => rows.push({ kind: 'del', text }));
      continue;
    }

    if (part.added) {
      blocks.forEach((text) => rows.push({ kind: 'add', text }));
      continue;
    }

    // Unchanged — keep `context` blocks nearest the surrounding changes.
    const isFirst = i === 0;
    const isLast = i === parts.length - 1;
    if (blocks.length <= context * 2 + 1) {
      blocks.forEach((text) => rows.push({ kind: 'ctx', text }));
      continue;
    }
    const head = isFirst ? [] : blocks.slice(0, context);
    const tail = isLast ? [] : blocks.slice(-context);
    const hidden = blocks.length - head.length - tail.length;
    head.forEach((text) => rows.push({ kind: 'ctx', text }));
    if (hidden > 0) rows.push({ kind: 'skip', count: hidden });
    tail.forEach((text) => rows.push({ kind: 'ctx', text }));
  }

  return rows;
}

// ─── rendering ──────────────────────────────────────────────────────────

const TINT = {
  add: 'color-mix(in oklab, var(--c-success) 10%, transparent)',
  del: 'color-mix(in oklab, var(--c-danger) 9%, transparent)',
} as const;

function ChangedBlock({
  kind,
  children,
}: {
  kind: 'add' | 'del';
  children: React.ReactNode;
}) {
  return (
    <div
      className="relative"
      style={{
        background: TINT[kind],
        borderLeft: `2px solid var(--c-${kind === 'add' ? 'success' : 'danger'})`,
        padding: '2px 12px 2px 14px',
        // Removed content stays legible but visibly demoted — striking it
        // through would make multi-line prose unreadable.
        opacity: kind === 'del' ? 0.72 : 1,
      }}
    >
      {children}
    </div>
  );
}

/** Word-level inline diff for a rewritten paragraph. */
function ModifiedParagraph({ before, after }: { before: string; after: string }) {
  const parts = useMemo(
    () => diffWords(stripInlineMarkers(before), stripInlineMarkers(after)),
    [before, after],
  );
  return (
    <div
      style={{
        borderLeft: '2px solid var(--c-accent)',
        padding: '2px 12px 2px 14px',
        background: 'color-mix(in oklab, var(--c-accent) 5%, transparent)',
      }}
    >
      <p
        className="text-ink"
        style={{ margin: '6px 0', fontSize: 15, lineHeight: 1.65 }}
      >
        {parts.map((part, i) => {
          if (!part.added && !part.removed) return <span key={i}>{part.value}</span>;
          return (
            <span
              key={i}
              style={{
                background: part.added ? TINT.add : TINT.del,
                color: part.added ? 'var(--c-text)' : 'var(--c-text-muted)',
                textDecoration: part.removed ? 'line-through' : undefined,
                textDecorationColor: 'color-mix(in oklab, var(--c-danger) 60%, transparent)',
                borderRadius: 3,
                padding: '1px 2px',
              }}
            >
              {part.value}
            </span>
          );
        })}
      </p>
    </div>
  );
}

export function CardDiffView({ baseline, current, context = 1 }: Props) {
  const [mode, setMode] = useState<Mode>('prose');
  const [expanded, setExpanded] = useState(false);

  const rows = useMemo(
    () =>
      buildRows(
        baseline,
        current,
        expanded ? Number.MAX_SAFE_INTEGER : context,
      ),
    [baseline, current, context, expanded],
  );

  const added = rows.filter((r) => r.kind === 'add' || r.kind === 'mod').length;
  const removed = rows.filter((r) => r.kind === 'del' || r.kind === 'mod').length;
  const hasCollapsed = rows.some((r) => r.kind === 'skip');

  return (
    <div className="rounded-lg border border-border overflow-hidden bg-bg">
      <div
        className="flex items-center gap-3 border-b border-border bg-bg-subtle"
        style={{ padding: '6px 10px', fontSize: 11 }}
      >
        <span className="font-mono tabular-nums text-success">+{added}</span>
        <span className="font-mono tabular-nums text-danger">−{removed}</span>
        <span className="text-ink-faint">
          {baseline === null ? 'new card' : 'edited'}
        </span>

        <div className="ml-auto flex items-center gap-3">
          {(hasCollapsed || expanded) && (
            <button
              onClick={() => setExpanded((v) => !v)}
              className="text-ink-faint hover:text-ink transition-colors"
              style={{ fontSize: 11 }}
            >
              {expanded ? 'Collapse' : 'Show full card'}
            </button>
          )}
          <button
            onClick={() => setMode((m) => (m === 'prose' ? 'source' : 'prose'))}
            className="text-ink-faint hover:text-ink transition-colors"
            style={{ fontSize: 11 }}
            title="Toggle between readable text and raw markdown"
          >
            {mode === 'prose' ? 'View source' : 'View text'}
          </button>
        </div>
      </div>

      <div
        className="thin-scroll"
        style={{ maxHeight: 460, overflowY: 'auto' }}
      >
        {mode === 'source' ? (
          <SourceDiff baseline={baseline} current={current} />
        ) : (
          <div style={{ padding: '4px 0' }}>
            {rows.map((row, i) => {
              if (row.kind === 'skip') {
                return (
                  <div
                    key={i}
                    className="text-ink-faint select-none flex items-center gap-2"
                    style={{ padding: '6px 14px', fontSize: 11 }}
                  >
                    <span className="h-px flex-1 bg-border" />⋯ {row.count}{' '}
                    unchanged block{row.count === 1 ? '' : 's'}
                    <span className="h-px flex-1 bg-border" />
                  </div>
                );
              }
              if (row.kind === 'mod') {
                return (
                  <ModifiedParagraph key={i} before={row.before} after={row.after} />
                );
              }
              if (row.kind === 'ctx') {
                return (
                  <div key={i} style={{ padding: '2px 14px', opacity: 0.55 }}>
                    <MarkdownRenderer content={row.text} className="max-w-none" />
                  </div>
                );
              }
              return (
                <ChangedBlock key={i} kind={row.kind}>
                  <MarkdownRenderer content={row.text} className="max-w-none" />
                </ChangedBlock>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

/** The original raw-markdown line diff, kept behind the "View source" toggle. */
function SourceDiff({
  baseline,
  current,
}: {
  baseline: string | null;
  current: string;
}) {
  const parts = useMemo(
    () => (baseline === null ? null : diffLines(baseline, current)),
    [baseline, current],
  );

  const lines: { kind: 'add' | 'del' | 'ctx'; text: string }[] = [];
  if (parts === null) {
    current.split('\n').forEach((text) => lines.push({ kind: 'add', text }));
  } else {
    parts.forEach((part) => {
      const ls = part.value.split('\n');
      if (ls[ls.length - 1] === '') ls.pop();
      const kind = part.added ? 'add' : part.removed ? 'del' : 'ctx';
      ls.forEach((text) => lines.push({ kind, text }));
    });
  }

  return (
    <pre
      className="font-mono overflow-x-auto"
      style={{ margin: 0, fontSize: 11.5, lineHeight: 1.6 }}
    >
      {lines.map((l, i) => (
        <div
          key={i}
          className={l.kind === 'ctx' ? 'text-ink-subtle' : 'text-ink'}
          style={{
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            background:
              l.kind === 'add' ? TINT.add : l.kind === 'del' ? TINT.del : 'transparent',
          }}
        >
          <span
            className="select-none inline-block text-center shrink-0"
            style={{
              width: 20,
              color:
                l.kind === 'add'
                  ? 'var(--c-success)'
                  : l.kind === 'del'
                    ? 'var(--c-danger)'
                    : 'var(--c-text-faint)',
            }}
          >
            {l.kind === 'add' ? '+' : l.kind === 'del' ? '−' : ' '}
          </span>
          {l.text || ' '}
        </div>
      ))}
    </pre>
  );
}
