import { useCallback, useEffect, useRef, useState } from 'react';
import { AlertTriangle, ChevronRight, RefreshCw, Sparkles } from 'lucide-react';
import {
  getBusinessPlanReadiness,
  type BPReadiness,
  type ReadinessVerdict,
} from '../services/api';
import { Progress } from './ui/progress';
import { Badge } from './ui/badge';
import { cn } from '../lib/utils';

type BadgeVariant = 'success' | 'accent' | 'warn' | 'neutral' | 'danger';

const VERDICT: Record<
  ReadinessVerdict,
  { label: string; variant: BadgeVariant }
> = {
  investor_ready: { label: 'Investor-ready', variant: 'success' },
  getting_there: { label: 'Getting there', variant: 'accent' },
  early: { label: 'Early draft', variant: 'neutral' },
  needs_fixes: { label: 'Needs fixes', variant: 'danger' },
  unknown: { label: '—', variant: 'neutral' },
};

function meterTone(overall: number): 'success' | 'accent' | 'warn' {
  if (overall >= 80) return 'success';
  if (overall >= 55) return 'accent';
  return 'warn';
}

/**
 * Shared readiness state: one fetch feeding both the sidebar section pills
 * and the readiness strip, so the section list isn't rendered twice.
 */
export function useReadiness(
  entrepreneurId: string | undefined,
  bpId: string | undefined,
  refreshKey?: number | string
) {
  const [data, setData] = useState<BPReadiness | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(false);
  // Stale-response guard: rapid refetches (agent writing several cards) or a
  // BP switch mid-flight must not let an older response land last and win.
  const reqIdRef = useRef(0);

  const reload = useCallback(async () => {
    if (!entrepreneurId || !bpId) {
      setData(null);
      return;
    }
    const reqId = ++reqIdRef.current;
    setLoading(true);
    setError(false);
    try {
      const result = await getBusinessPlanReadiness(entrepreneurId, bpId);
      if (reqId === reqIdRef.current) setData(result);
    } catch {
      if (reqId === reqIdRef.current) setError(true);
    } finally {
      if (reqId === reqIdRef.current) setLoading(false);
    }
  }, [entrepreneurId, bpId]);

  useEffect(() => {
    void reload();
  }, [reload, refreshKey]);

  return { data, loading, error, reload };
}

interface ReadinessStripProps {
  data: BPReadiness | null;
  loading: boolean;
  error: boolean;
  onReload: () => void;
  onSelectSection?: (slug: string) => void;
  className?: string;
}

/**
 * Slim readiness strip: overall score + meter + verdict + the "do next"
 * checklist. Per-section status lives in the workspace sidebar (tinted count
 * pills), not here — the section list is never duplicated.
 */
export function ReadinessPanel({
  data,
  loading,
  error,
  onReload,
  onSelectSection,
  className,
}: ReadinessStripProps) {
  if (loading && !data) {
    return (
      <div className={cn('rounded-lg border border-border bg-bg-elev p-4', className)}>
        <div className="h-2 w-full animate-pulse rounded-full bg-bg-muted" />
        <p className="mt-2 text-xs text-ink-faint">Assessing readiness…</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className={cn('rounded-lg border border-border bg-bg-elev p-4', className)}>
        <button
          onClick={onReload}
          className="flex items-center gap-1.5 text-xs text-ink-muted transition-colors hover:text-ink"
        >
          <RefreshCw className="h-3.5 w-3.5" /> Couldn’t load readiness — retry
        </button>
      </div>
    );
  }

  const verdict = VERDICT[data.verdict] ?? VERDICT.unknown;
  const topGaps = data.whats_missing.slice(0, 4);

  return (
    <div
      className={cn(
        'rounded-lg border border-border bg-bg-elev shadow-sm',
        className
      )}
    >
      <div className="flex items-center justify-between gap-4 p-4 pb-3">
        <div className="flex items-center gap-3">
          <Sparkles className="h-4 w-4 shrink-0 text-accent" />
          <div>
            <div className="flex items-baseline gap-2">
              <span className="font-serif text-3xl leading-none tracking-tight text-ink">
                {data.overall}
              </span>
              <span className="text-xs text-ink-faint">/ 100</span>
              <Badge variant={verdict.variant}>{verdict.label}</Badge>
            </div>
            <p className="tracking-widest-em mt-1 text-[10px] text-ink-faint">
              Investor readiness
            </p>
          </div>
        </div>
        <button
          onClick={onReload}
          title="Refresh readiness"
          className="text-ink-faint transition-colors hover:text-ink"
        >
          <RefreshCw className={cn('h-3.5 w-3.5', loading && 'animate-spin')} />
        </button>
      </div>

      <div className={cn('px-4', topGaps.length === 0 && 'pb-4')}>
        <Progress value={data.overall} tone={meterTone(data.overall)} />
      </div>

      {topGaps.length > 0 && (
        <div className="p-4 pt-3">
          <p className="tracking-widest-em mb-2 flex items-center gap-1.5 text-[10px] font-semibold text-ink-subtle">
            <AlertTriangle className="h-3 w-3 text-warn" /> Do next
          </p>
          <ul className="flex flex-col gap-1">
            {topGaps.map((g, i) => (
              <li key={`${g.slug}-${i}`}>
                <button
                  onClick={() => onSelectSection?.(g.slug)}
                  className="group flex w-full items-start gap-1.5 rounded-sm px-1.5 py-1 text-left text-xs text-ink-muted transition-colors hover:bg-bg-muted hover:text-ink"
                >
                  <ChevronRight className="mt-0.5 h-3 w-3 shrink-0 text-ink-faint transition-colors group-hover:text-accent" />
                  <span>
                    <span className="font-medium text-ink">{g.section}:</span>{' '}
                    {g.prompt}
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
