import { PageHeader } from "@/components/AppShell";

/**
 * Consent — the shell's one page, and deliberately empty of product.
 *
 * It exists so the module's nav entry leads somewhere rather than to a
 * redirect, which is what makes "a disabled module contributes no nav" a claim
 * about the server's answer instead of a claim about a dead link. What Consent
 * will actually do — drafting, contactability auditing, non-compliance — waits
 * for documents that have not arrived; anything sketched here would read as a
 * requirement later.
 */
export default function ConsentPage() {
  return (
    <div>
      <PageHeader
        title="Consent"
        description="This module is installed and switched on. It has no features yet."
      />
      <p className="max-w-prose text-sm text-muted-foreground">
        Consent ships as a shell: it owns its own database table and its own
        migration chain, so the module system has something real to install,
        migrate, enable and disable. The product itself is not designed yet, and
        nothing on this page is a preview of it.
      </p>
    </div>
  );
}
