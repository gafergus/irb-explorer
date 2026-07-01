import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { getBrandVersions, postBrandDeactivate, postBrandRollback } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useBrand } from "@/hooks/useBrand";

function hostOf(url: string): string {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

/**
 * Switch the active brand: revert to any previously-confirmed institution kit,
 * or back to the default (un-branded) theme. Same-site versions are collapsed
 * to their most recent entry so the list stays free of duplicates. Changes take
 * effect immediately (the theme + band re-fetch via the invalidated queries).
 */
export function RevertPanel() {
  const qc = useQueryClient();
  const brand = useBrand();
  const versions = useQuery({ queryKey: ["brand", "versions"], queryFn: getBrandVersions });

  const onSuccess = async () => {
    await qc.invalidateQueries({ queryKey: ["brand", "active"] });
    await qc.invalidateQueries({ queryKey: ["brand", "versions"] });
  };
  const rollback = useMutation({ mutationFn: (id: number) => postBrandRollback(id), onSuccess });
  const deactivate = useMutation({ mutationFn: () => postBrandDeactivate(), onSuccess });
  const busy = rollback.isPending || deactivate.isPending;

  // Most recent confirmed version per host — collapses re-extraction duplicates.
  const seen = new Set<string>();
  const deduped = (versions.data ?? [])
    .filter((v) => v.confirmed_at)
    .filter((v) => {
      const h = hostOf(v.source_url);
      if (seen.has(h)) return false;
      seen.add(h);
      return true;
    });

  const activeHost = brand?.source_url ? hostOf(brand.source_url) : null;
  const onDefault = !brand;

  return (
    <Card className="p-4 mt-4">
      <h2 className="font-medium mb-1">Revert to a previous brand</h2>
      <p className="text-sm text-muted-foreground mb-3">
        Switch the active kit to an earlier institution or back to the default. Takes effect immediately.
      </p>
      <ul className="divide-y">
        <li className="flex items-center justify-between gap-4 py-2 text-sm">
          <span className="flex items-center gap-2">
            <span className="inline-flex">
              <span className="h-4 w-4 rounded-l border bg-white" />
              <span className="h-4 w-4 rounded-r border border-l-0 bg-black" />
            </span>
            Default (no branding)
          </span>
          {onDefault ? (
            <span className="text-xs text-muted-foreground">Active</span>
          ) : (
            <Button variant="outline" size="sm" disabled={busy} onClick={() => deactivate.mutate()}>
              Revert
            </Button>
          )}
        </li>
        {deduped.map((v) => {
          const isActive = activeHost !== null && hostOf(v.source_url) === activeHost;
          return (
            <li key={v.id} className="flex items-center justify-between gap-4 py-2 text-sm">
              <span>
                <span className="font-mono">{hostOf(v.source_url)}</span>
                <span className="text-muted-foreground"> · v{v.id}</span>
              </span>
              {isActive ? (
                <span className="text-xs text-muted-foreground">Active</span>
              ) : (
                <Button variant="outline" size="sm" disabled={busy} onClick={() => rollback.mutate(v.id)}>
                  Revert
                </Button>
              )}
            </li>
          );
        })}
      </ul>
      {(rollback.isError || deactivate.isError) && (
        <p className="text-destructive text-sm mt-2">
          {String(rollback.error ?? deactivate.error)}
        </p>
      )}
    </Card>
  );
}
