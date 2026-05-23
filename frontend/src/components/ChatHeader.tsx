/**
 * ChatHeader — slim header above the CopilotChat sidebar.
 *
 *   • {primary text}           [actions]   [Kimi 2.6 ◇]
 *
 * Single 40px line. The primary text is the most contextually useful
 * label (a conversation title, a BP being viewed) — no persona label,
 * since "Co-author" / "Investor assistant" added cognitive cost without
 * telling the user anything they didn't already know from the page.
 *
 * The colored dot on the left is a live indicator: emerald = chat ready,
 * amber = pending init, gray = unknown. Defaults to emerald because by
 * the time the header is visible, CopilotKit has registered.
 */

interface Props {
  /** Primary line — usually a conversation title or the open BP title. */
  primary: string;
  /** Optional small label rendered in front of `primary`, e.g. an
   *  uppercased context tag like a BP name or persona scope. */
  context?: string | null;
  /** Right-side actions (icon buttons). Rendered before the attribution. */
  actions?: React.ReactNode;
  /** Status dot tone. */
  status?: 'live' | 'pending' | 'idle';
}

export function ChatHeader({ primary, context, actions, status = 'live' }: Props) {
  const dotColor =
    status === 'live'
      ? 'var(--c-success)'
      : status === 'pending'
        ? 'var(--c-warn)'
        : 'var(--c-text-faint)';
  return (
    <div
      className="flex items-center gap-2 border-b border-border bg-bg shrink-0"
      style={{ height: 40, paddingInline: 12 }}
    >
      <span
        aria-hidden
        className="shrink-0 rounded-full"
        style={{
          width: 6,
          height: 6,
          background: dotColor,
          boxShadow: `0 0 0 2px color-mix(in oklab, ${dotColor} 22%, transparent)`,
        }}
      />
      <div className="min-w-0 flex-1 flex items-baseline gap-1.5">
        {context && (
          <span
            className="font-mono tracking-widest-em text-ink-faint shrink-0"
            style={{ fontSize: 9.5 }}
          >
            {context}
          </span>
        )}
        <span
          className="text-ink truncate"
          style={{ fontSize: 13, fontWeight: 500, lineHeight: 1.2 }}
        >
          {primary}
        </span>
      </div>
      {actions && (
        <div className="flex items-center gap-0.5 shrink-0">{actions}</div>
      )}
      <PoweredByBadge />
    </div>
  );
}

/**
 * 24px square hover button — used inside ChatHeader actions.
 */
export function HeaderIconBtn({
  icon,
  onClick,
  title,
  badge,
}: {
  icon: React.ReactNode;
  onClick: () => void;
  title: string;
  badge?: string | number;
}) {
  return (
    <button
      onClick={onClick}
      title={title}
      aria-label={title}
      className="relative inline-flex items-center justify-center text-ink-muted hover:text-ink hover:bg-bg-muted rounded-md transition-colors shrink-0"
      style={{ width: 24, height: 24 }}
    >
      {icon}
      {badge !== undefined && badge !== '' && Number(badge) > 0 && (
        <span
          className="absolute -top-0.5 -right-0.5 inline-flex items-center justify-center rounded-full bg-accent text-white font-mono"
          style={{
            minWidth: 12,
            height: 12,
            padding: '0 3px',
            fontSize: 8.5,
            lineHeight: 1,
          }}
        >
          {badge}
        </span>
      )}
    </button>
  );
}

/**
 * The diamond + "Kimi 2.6" attribution chip. Lives inline in the chat
 * header; replaces the default CopilotKit floating footer.
 *
 * The diamond is an 8px square rotated 45°, rendered with a subtle
 * gradient. Hovering shows a tooltip describing the stack.
 */
export function PoweredByBadge() {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border border-border bg-bg-muted text-ink-muted shrink-0"
      style={{
        height: 18,
        padding: '0 7px 0 5px',
        fontSize: 10,
        fontWeight: 500,
      }}
      title="Powered by CopilotKit + Kimi K2.6 (Moonshot)"
    >
      <span
        aria-hidden
        style={{
          display: 'inline-block',
          width: 7,
          height: 7,
          background:
            'linear-gradient(135deg, var(--c-accent), var(--c-text))',
          transform: 'rotate(45deg)',
          borderRadius: 1,
        }}
      />
      <span className="font-mono tracking-tight" style={{ fontSize: 9.5 }}>
        Kimi 2.6
      </span>
    </span>
  );
}
