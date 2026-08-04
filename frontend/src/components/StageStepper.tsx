import { Check, ChevronRight, MinusCircle } from "lucide-react";
import { cn } from "@/lib/utils";

export type StageApplicability =
  | "pending"
  | "applicable"
  | "not_applicable"
  | "skipped";

export type StageName =
  | "intake"
  | "jurisdictional"
  | "triage"
  | "review"
  | "determination"
  | "post_approval";

export interface Stage {
  name: StageName;
  applicability: StageApplicability;
  completedAt?: string | null;
}

const STAGE_LABEL: Record<StageName, string> = {
  intake: "Intake",
  jurisdictional: "Jurisdictional",
  triage: "Triage",
  review: "Review",
  determination: "Determination",
  post_approval: "Post-Approval",
};

interface Props {
  stages: Stage[];
  currentStage?: StageName;
  onStageClick?: (name: StageName) => void;
}

export function StageStepper({ stages, currentStage, onStageClick }: Props) {
  return (
    <ol className="flex w-full items-center gap-1">
      {stages.map((stage, idx) => {
        const isCurrent = stage.name === currentStage;
        const skipped = stage.applicability === "not_applicable" ||
          stage.applicability === "skipped";
        const complete = !!stage.completedAt && stage.applicability === "applicable";
        return (
          <li key={stage.name} className="flex flex-1 items-center gap-1">
            <button
              type="button"
              onClick={() => onStageClick?.(stage.name)}
              className={cn(
                "group flex flex-1 flex-col items-start gap-1 rounded-md px-3 py-2 text-left text-sm transition-colors",
                "hover:bg-accent",
                isCurrent && "bg-accent",
                skipped && "opacity-60",
              )}
            >
              <div className="flex items-center gap-2">
                <span
                  className={cn(
                    "flex h-6 w-6 items-center justify-center rounded-full border text-xs font-medium",
                    complete && "border-success bg-success text-success-foreground",
                    skipped && "border-muted-foreground bg-muted text-muted-foreground",
                    isCurrent &&
                      !complete &&
                      "border-primary bg-primary text-primary-foreground",
                    !complete && !skipped && !isCurrent && "border-border bg-background text-foreground",
                  )}
                >
                  {complete ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : skipped ? (
                    <MinusCircle className="h-3.5 w-3.5" />
                  ) : (
                    idx + 1
                  )}
                </span>
                <span
                  className={cn(
                    "font-medium",
                    skipped && "line-through",
                  )}
                >
                  {STAGE_LABEL[stage.name]}
                </span>
              </div>
              <span className="text-xs text-muted-foreground">
                {stage.applicability.replace("_", " ")}
              </span>
            </button>
            {idx < stages.length - 1 && (
              <ChevronRight className="h-4 w-4 text-muted-foreground/50" />
            )}
          </li>
        );
      })}
    </ol>
  );
}
