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
      className="text-left bg-white border border-gray-200 rounded-xl p-4 hover:shadow-md hover:border-emerald-200 transition-all group"
    >
      <div className="flex items-start justify-between gap-2 mb-2">
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-9 h-9 bg-emerald-100 rounded-full flex items-center justify-center shrink-0">
            <Building2 className="w-4 h-4 text-emerald-700" />
          </div>
          <div className="min-w-0">
            <h3 className="text-sm font-semibold text-gray-900 truncate group-hover:text-emerald-800">
              {ent.name}
            </h3>
            {ent.company && (
              <div className="text-[11px] text-gray-500 truncate">
                {ent.company}
              </div>
            )}
          </div>
        </div>
        <ArrowRight className="w-4 h-4 text-gray-300 group-hover:text-emerald-700 shrink-0 mt-1" />
      </div>

      {ent.description ? (
        <p className="text-xs text-gray-600 mb-2 line-clamp-2">
          {ent.description}
        </p>
      ) : (
        <p className="text-[11px] italic text-gray-400 mb-2">
          No description on file.
        </p>
      )}

      <div className="flex items-center gap-1.5 flex-wrap">
        {ent.industry && (
          <span className="text-[10px] bg-gray-100 text-gray-600 px-2 py-0.5 rounded-full">
            {ent.industry}
          </span>
        )}
        <span className="inline-flex items-center gap-1 text-[10px] text-gray-500">
          <Briefcase className="w-3 h-3" />
          {ent.bp_count} BP{ent.bp_count === 1 ? '' : 's'}
        </span>
        {ent.public_bp_count > 0 && (
          <span className="inline-flex items-center gap-1 text-[10px] text-emerald-700">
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
      <span className="inline-flex items-center gap-1 text-[10px] bg-emerald-50 text-emerald-700 px-2 py-0.5 rounded-full font-medium ml-auto">
        <CheckCircle2 className="w-3 h-3" /> Following
      </span>
    );
  }
  if (status === 'pending') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] bg-amber-50 text-amber-700 px-2 py-0.5 rounded-full font-medium ml-auto">
        <Clock className="w-3 h-3" /> Pending
      </span>
    );
  }
  if (status === 'denied') {
    return (
      <span className="inline-flex items-center gap-1 text-[10px] bg-gray-100 text-gray-500 px-2 py-0.5 rounded-full ml-auto">
        Denied
      </span>
    );
  }
  return null;
}
