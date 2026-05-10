/**
 * Avatar — initials with deterministic palette tint.
 *
 * Picks a color from a 7-palette ring based on the name's char-code sum,
 * so the same name always lands in the same color. This gives a sense of
 * "we know this person" without storing avatar images.
 */

interface Props {
  name?: string | null;
  size?: number;
  className?: string;
}

const BG_PALETTE = [
  '#fee4e2',
  '#fef3c7',
  '#dbeafe',
  '#dcfce7',
  '#fce7f3',
  '#e0e7ff',
  '#ccfbf1',
];
const FG_PALETTE = [
  '#9f1239',
  '#92400e',
  '#1e3a8a',
  '#166534',
  '#9d174d',
  '#3730a3',
  '#115e59',
];

export function Avatar({ name, size = 28, className = '' }: Props) {
  const safe = (name ?? '?').trim() || '?';
  const initials = safe
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join('')
    .toUpperCase();
  const idx =
    safe.split('').reduce((a, c) => a + c.charCodeAt(0), 0) % BG_PALETTE.length;
  return (
    <span
      className={`inline-flex items-center justify-center font-semibold shrink-0 ${className}`}
      style={{
        width: size,
        height: size,
        borderRadius: size * 0.3,
        background: BG_PALETTE[idx],
        color: FG_PALETTE[idx],
        fontSize: size * 0.4,
        letterSpacing: '-0.02em',
      }}
      aria-label={safe}
    >
      {initials}
    </span>
  );
}
