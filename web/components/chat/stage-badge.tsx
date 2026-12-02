import { Badge } from "@/components/ui/badge";
import { stageLabel } from "@/lib/events/labels";
import type { components } from "@/lib/api/schema";

type Idea = components["schemas"]["Idea"];

/** The idea's stage, shown beside the "Metis" label of the message that holds the live run. */
export function StageBadge({ stage }: { stage: Idea["stage"] }) {
  return (
    <Badge variant="outline" className="h-badge px-1.5 text-meta font-normal" aria-label={`Stage: ${stageLabel(stage)}`}>
      {stageLabel(stage)}
    </Badge>
  );
}
