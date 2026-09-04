interface Props {
  grantedBy?: string;
  expiresAt?: string;
}

/**
 * Vendor access must never be ambient. While a super-admin grant is live this
 * sits on every page, naming who granted it and when it lapses — so nobody,
 * including the vendor, forgets which hat they are wearing.
 *
 * `grantedBy`/`expiresAt` come from the caller (see `useActiveGrant` in
 * `@/hooks/useAdmin`), not fetched here — this component only knows how to
 * say what it's given, and renders nothing when there is nothing to say.
 */
export function ElevatedBanner({ grantedBy, expiresAt }: Props) {
  if (!grantedBy || !expiresAt) return null;
  return (
    <div
      role="status"
      className="border-b border-warning/40 bg-warning/10 px-4 py-2 text-center text-sm text-foreground"
    >
      Vendor access is active — granted by <strong>{grantedBy}</strong>,
      expires {new Date(expiresAt).toLocaleString()}.
    </div>
  );
}
