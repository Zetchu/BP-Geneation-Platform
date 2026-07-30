/**
 * EntrepreneurCard — reduced-info card for the investor browse grid.
 *
 * Shows: name, company, industry pill, description (truncated), BP count
 * (total + public), follow-status pill (none / pending / active / denied).
 * Click → public profile.
 */

import {
  ArrowRight,
  Building2,
  Briefcase,
  CheckCircle2,
  Clock,
  Globe2,
} from 'lucide-react';
import type { DiscoverableEntrepreneur } from '../services/investorApi';

interface Props {
  ent: DiscoverableEntrepreneur;
  onClick: () => void;
}

export function EntrepreneurCard({ ent, onClick }: Props) {
  return (
    <button
      onClick={onClick}
      className="text-left bg-bg-elev border border-border rounded-xl p-4 hover:shadow-md hover:border-accent/40 transition-all group"
    >
      <div className="flex items-start justify-between gap-2 mb-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-9 h-9 bg-accent-soft rounded-full flex items-center justify-center shrink-0">
            <Building2 className="w-4 h-4 text-accent-text" />
          </div>
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-ink truncate group-hover:text-accent-text">
              {ent.name}
            </h3>
            {ent.company && (
              <div className="text-[11px] text-ink-subtle truncate">
                {ent.company}
              </div>
            )}
          </div>
        </div>
        <ArrowRight className="w-4 h-4 text-ink-faint group-hover:text-accent shrink-0 mt-1" />
      </div>

      {ent.description ? (
        <p className="text-xs text-ink-muted mb-2 line-clamp-2">
          {ent.description}
        </p>
      ) : (
        <p className="text-[11px] italic text-ink-faint mb-2">
          No description on file.
        </p>
      )}

      <div className="flex items-center gap-1.5 flex-wrap">
        {ent.industry && (
          <span className="text-[10px] bg-bg-muted text-ink-subtle px-2 py-0.5 rounded-full">
            {ent.industry}
          </span>
        )}
        <span className="inline-flex items-center gap-1 text-[10px] text-ink-subtle">
          <Briefcase className="w-3 h-3" />
          {ent.bp_count} BP{ent.bp_count === 1 ? '' : 's'}
        </span>
        {ent.public_bp_count > 0 && (
          <span className="inline-flex items-center gap-1 text-[10px] text-viz-public">
            <Globe2 className="w-3 h-3" />
            {ent.public_bp_count} public
          </span>
        )}
        <FollowStatusPill status={ent.follow_status ?? null} />
      </div>
    </button>
  );
}

function FollowStatusPill({
  status,
}: {
  status: 'pending' | 'active' | 'denied' | null;
}) {
  if (status === 'active') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] bg-success-soft text-success px-2 py-0.5 rounded-full font-medium ml-auto">
        <CheckCircle2 className="w-3 h-3" /> Following
      </span>
    );
  }
  if (status === 'pending') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] bg-warn-soft text-warn px-2 py-0.5 rounded-full font-medium ml-auto">
        <Clock className="w-3 h-3" /> Pending
      </span>
    );
  }
  if (status === 'denied') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] bg-bg-muted text-ink-subtle px-2 py-0.5 rounded-full ml-auto">
        Denied
      </span>
    );
  }
  return null;
}
