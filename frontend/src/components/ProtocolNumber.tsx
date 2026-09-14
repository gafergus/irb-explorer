/**
 * The institution's own identifier for a study, shown on the study header
 * and editable in place.
 *
 * SME round two, item 4 (2026-09-14). IRB staff refer to a study by its
 * protocol number, not by its title and never by a UUID, so it is on the
 * header where the eye lands first. Editable at any open status — it is the
 * office's label, not part of what was reviewed — and blank clears it.
 */

import { useEffect, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { usePatchStudy } from "@/hooks/useStudies";

export function ProtocolNumber({
  studyId,
  value,
  editable,
}: {
  studyId: string;
  value: string | null | undefined;
  /** False on a closed study: nothing changes on it. */
  editable: boolean;
}) {
  const patch = usePatchStudy(studyId);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value ?? "");

  // A refetch that changes the value while the field is closed should show
  // the new value; one that arrives mid-edit must not overwrite the typing.
  useEffect(() => {
    if (!editing) setDraft(value ?? "");
  }, [value, editing]);

  const save = () => {
    patch.mutate(
      { protocol_number: draft.trim() },
      {
        onSuccess: () => {
          setEditing(false);
          toast.success(draft.trim() ? "Protocol number saved." : "Protocol number cleared.");
        },
        onError: (err) => toast.error(err instanceof Error ? err.message : "Could not save"),
      },
    );
  };

  if (editing) {
    return (
      <form
        className="inline-flex items-center gap-1"
        onSubmit={(e) => {
          e.preventDefault();
          save();
        }}
      >
        <Input
          aria-label="Protocol number"
          title="The institution's own identifier for this study"
          className="h-7 w-44 font-mono text-xs"
          value={draft}
          maxLength={64}
          autoFocus
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Escape") {
              setDraft(value ?? "");
              setEditing(false);
            }
          }}
        />
        <Button type="submit" size="sm" disabled={patch.isPending}>
          {patch.isPending ? "Saving…" : "Save"}
        </Button>
        <Button
          type="button"
          size="sm"
          variant="ghost"
          onClick={() => {
            setDraft(value ?? "");
            setEditing(false);
          }}
        >
          Cancel
        </Button>
      </form>
    );
  }

  return (
    <span className="inline-flex items-center gap-1">
      {value ? (
        <code className="text-sm">{value}</code>
      ) : (
        <span className="text-sm text-muted-foreground">no protocol number</span>
      )}
      {editable && (
        <Button
          type="button"
          size="sm"
          variant="ghost"
          className="h-6 px-2 text-xs"
          title="Set the protocol number — the institution's own identifier for this study"
          onClick={() => setEditing(true)}
        >
          {value ? "Edit" : "Set"}
        </Button>
      )}
    </span>
  );
}
