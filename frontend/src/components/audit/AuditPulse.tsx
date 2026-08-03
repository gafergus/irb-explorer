import { useAuditSummary } from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import type { DayCount, TypeCount } from "@/api/admin";

function Tile({ label, value }: { label: string; value: number }) {
  return (
    <div className="rounded-lg border p-3">
      <div className="text-2xl font-semibold tabular-nums">{value.toLocaleString()}</div>
      <div className="text-xs text-muted-foreground">{label}</div>
    </div>
  );
}

/** Hand-rolled SVG deliberately: every dependency is bundle weight in a
 *  PyInstaller desktop app, and these three visuals are simple. */
export function AuditPulse({ filter }: { filter: AuditFilterState }) {
  const { data } = useAuditSummary(filter);
  if (!data) return <div className="text-sm text-muted-foreground">Loading…</div>;

  const days: DayCount[] = data.by_day ?? [];
  const peak = Math.max(1, ...days.map((d) => d.count));
  const topTypes: TypeCount[] = (data.by_type ?? []).slice(0, 8);
  const typePeak = Math.max(1, ...topTypes.map((t) => t.count));

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label="Events" value={data.total} />
        <Tile label="Failures" value={data.failures} />
        <Tile label="Submissions" value={data.distinct_submissions} />
        <Tile label="Event types" value={(data.by_type ?? []).length} />
      </div>

      <div className="rounded-lg border p-4">
        <div className="text-sm font-medium mb-2">Volume by day</div>
        <svg viewBox={`0 0 ${Math.max(days.length * 12, 60)} 60`} className="w-full h-24"
             role="img" aria-label="Audit event volume by day">
          {days.map((d, i) => (
            <rect key={d.day} x={i * 12} y={60 - (d.count / peak) * 58}
                  width={9} height={Math.max(1, (d.count / peak) * 58)}
                  fill="hsl(var(--primary))">
              <title>{`${d.day}: ${d.count}`}</title>
            </rect>
          ))}
        </svg>
      </div>

      <div className="rounded-lg border p-4">
        <div className="text-sm font-medium mb-2">Top event types</div>
        <div className="space-y-1">
          {topTypes.map((t) => (
            <div key={t.event_type} className="flex items-center gap-2 text-xs">
              <span className="w-56 truncate font-mono">{t.event_type}</span>
              <div className="flex-1 bg-muted rounded h-3">
                <div className="h-3 rounded bg-[hsl(var(--primary))]"
                     style={{ width: `${(t.count / typePeak) * 100}%` }} />
              </div>
              <span className="w-12 text-right tabular-nums">{t.count}</span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
