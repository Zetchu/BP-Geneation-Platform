/**
 * VizPill — visibility tier badge. NEVER re-color the three tiers; the
 * design system reserves them as a load-bearing vocabulary so users can
 * scan visibility at a glance.
 *
 *   private    → warm gray   (only the entrepreneur)
 *   followship → blue        (approved followers)
 *   public     → green       (anyone in the network)
 */

import { Globe2, Lock, UsersRound } from 'lucide-react';

export type VizTier = 'private' | 'followship' | 'public';

interface Props {
  tier: VizTier;
  size?: 'xs' | 'sm';
  withLabel?: boolean;
  className?: string;
}

export function VizPill({ tier, size = 'sm', withLabel = true, className = '' }: Props) {
  const Icon = tier === 'public' ? Globe2 : tier === 'followship' ? UsersRound : Lock;
  const label = tier === 'public' ? 'Public' : tier === 'followship' ? 'Followship' : 'Private';
  const padding = size === 'xs' ? 'px-1.5 py-px text-[10px]' : 'px-2 py-0.5 text-[11px]';
  return (
    <span className={`pill pill-${tier} inline-flex items-center gap-1 ${padding} ${className}`}>
      <Icon className={size === 'xs' ? 'w-2.5 h-2.5' : 'w-3 h-3'} />
      {withLabel && label}
    </span>
  );
}

/** Just the colored dot — for dense contexts like card grids. */
export function VizDot({
  tier,
  size = 6,
  className = '',
}: {
  tier: VizTier;
  size?: number;
  className?: string;
}) {
  const color =
    tier === 'public'
      ? 'var(--c-public)'
      : tier === 'followship'
        ? 'var(--c-followship)'
        : 'var(--c-private)';
  return (
    <span
      className={`inline-block rounded-full shrink-0 ${className}`}
      style={{ width: size, height: size, background: color }}
    />
  );
}
