import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { useCreateStudy } from "@/hooks/useStudies";

export default function NewStudyPage() {
  const nav = useNavigate();
  const create = useCreateStudy();
  const [title, setTitle] = useState("");
  const [piName, setPiName] = useState("");
  const [description, setDescription] = useState("");

  const canSubmit = title.trim() && piName.trim() && !create.isPending;

  return (
    <div className="mx-auto max-w-2xl p-8">
      <header className="mb-8">
        <h1 className="text-2xl font-semibold tracking-tight">New Study</h1>
        <p className="text-sm text-muted-foreground">
          Create a draft study. You can attach documents on the next screen.
        </p>
      </header>

      <Card>
        <CardHeader>
          <CardTitle>Study details</CardTitle>
          <CardDescription>
            Title and PI name are required. Description is optional.
          </CardDescription>
        </CardHeader>
        <CardContent>
          <form
            className="flex flex-col gap-4"
            onSubmit={(e) => {
              e.preventDefault();
              if (!canSubmit) return;
              create.mutate(
                {
                  title: title.trim(),
                  pi_name: piName.trim(),
                  description: description.trim() || null,
                },
                {
                  onSuccess: (s) => {
                    toast.success(`Study ${s.id.slice(0, 8)} created.`);
                    nav(`/studies/${s.id}`);
                  },
                  onError: (err) =>
                    toast.error(
                      err instanceof Error ? err.message : "Create failed",
                    ),
                },
              );
            }}
          >
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Title</span>
              <input
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
                maxLength={255}
                required
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">PI name</span>
              <input
                value={piName}
                onChange={(e) => setPiName(e.target.value)}
                className="h-9 rounded-md border border-border bg-background px-2 text-sm"
                maxLength={255}
                required
              />
            </label>
            <label className="flex flex-col gap-1 text-sm">
              <span className="font-medium">Description (optional)</span>
              <textarea
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="min-h-[80px] rounded-md border border-border bg-background px-2 py-1.5 text-sm"
                maxLength={2000}
              />
            </label>
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="outline"
                onClick={() => nav("/")}
                disabled={create.isPending}
              >
                Cancel
              </Button>
              <Button type="submit" disabled={!canSubmit}>
                {create.isPending ? "Creating…" : "Create study"}
              </Button>
            </div>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
