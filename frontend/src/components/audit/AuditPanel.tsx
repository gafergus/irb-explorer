import { useCallback, useMemo } from "react";
import { useSearchParams } from "react-router-dom";

import {
  AUDIT_FILTER_URL_KEYS,
  auditFilterFromParams,
  auditFilterParams,
  useAuditEvents,
  useAuditVerify,
} from "@/hooks/useAdmin";
import type { AuditFilterState } from "@/hooks/useAdmin";
import { AuditExport } from "@/components/audit/AuditExport";
import { AuditFilterBar } from "@/components/audit/AuditFilterBar";
import { AuditPulse } from "@/components/audit/AuditPulse";
import { AuditTimeline } from "@/components/audit/AuditTimeline";

/** Admin → Audit. Three regions over one shared filter: Pulse (aggregates),
 *  Timeline (browse), Export (download). The chain-integrity banner surfaces
 *  above all three but never blocks them.
 *
 *  Filter state lives in the URL, so a filtered view is bookmarkable and can
 *  be pasted to a colleague (spec §1) — which is also what makes a stale or
 *  hand-edited cursor ordinary traffic, and why the events route validates
 *  its params (see src/audit/query.py's cursor note). */
export function AuditPanel({ submissionId }: { submissionId?: string } = {}) {
  const [params, setParams] = useSearchParams();

  // Derived, not mirrored into useState: one source of truth means Back and
  // Forward restore the filter for free, and a pasted URL cannot disagree
  // with what is rendered.
  //
  // `submissionId` pins the panel to one submission — the study record's
  // audit panel (2026-09-14). Applied AFTER the URL so a stale or pasted
  // `submission_id` param cannot show a different submission's trail inside
  // this study's page; every other field still round-trips through the URL.
  const filter = useMemo(() => {
    const fromUrl = auditFilterFromParams(params);
    return submissionId ? { ...fromUrl, submission_id: submissionId } : fromUrl;
  }, [params, submissionId]);

  const setFilter = useCallback(
    (next: AuditFilterState) => {
      setParams(
        (prev) => {
          // Serialised by the SAME function the API calls use, so the URL and
          // the requests cannot drift. Non-filter params (the admin tab, a
          // future control) are carried through untouched rather than dropped.
          const out = new URLSearchParams(prev);
          AUDIT_FILTER_URL_KEYS.forEach((k) => out.delete(k));
          auditFilterParams(next).forEach((v, k) => out.append(k, v));
          return out;
        },
        { replace: true },
      );
    },
    [setParams],
  );

  const events = useAuditEvents(filter);
  const verify = useAuditVerify();
  const total = events.data?.pages[0]?.total;

  return (
    <div className="space-y-4">
      {/* Surface prominently, never block: a broken chain is evidence to
          investigate, not a reason to halt an IRB office — and refusing to
          export would deny an investigator the record they need. */}
      {verify.data && verify.data.ok === false && (
        <div className="rounded-lg border border-danger bg-danger/10 p-3 text-sm text-danger">
          <strong>Audit chain integrity check failed.</strong> The record diverges
          at event <code>{verify.data.first_divergent_id}</code>
          {verify.data.first_divergent_at
            ? ` (${String(verify.data.first_divergent_at).slice(0, 19)})`
            : ""}. Events before that point still verify. Export remains available.
        </div>
      )}

      <AuditFilterBar
        value={filter}
        onChange={setFilter}
        total={total}
        lockedSubmission={Boolean(submissionId)}
      />

      <div className="grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2"><AuditPulse filter={filter} /></div>
        <AuditExport filter={filter} total={total} />
      </div>

      <AuditTimeline filter={filter} />
    </div>
  );
}
