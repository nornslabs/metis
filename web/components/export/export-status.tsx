"use client";

import { ExternalLink, Loader2, XCircle } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { usePathname, useSearchParams } from "next/navigation";

import { PaneBanner } from "@/components/panel/pane-banner";
import { useStartExport } from "@/components/export/use-start-export";
import { useCancelRun } from "@/lib/api/mutations/use-cancel-run";
import { Button, buttonVariants } from "@/components/ui/button";
import { useIdeaExport } from "@/lib/api/queries/use-export-summaries";
import { useRuns } from "@/lib/api/queries/use-runs";
import { useFlags } from "@/lib/api/queries/use-flags";
import { exportStatusView, progressLine, progressPercent, type ExportStatusView } from "@/lib/export/status";
import { useLiveExport } from "@/lib/export/live-export";
import { isActiveStatus } from "@/lib/events/reducer";
import { withSettingsTab } from "@/lib/settings/tab";

const LINK_CLASS = buttonVariants({ size: "sm" });
const ALREADY_RUNNING_MESSAGE = "A run is already in progress for this idea.";

function Counts({ created, updated, links }: { created: number; updated: number; links: number }) {
  return (
    <p className="text-meta text-muted-foreground">{`${created} created · ${updated} updated · ${links} links`}</p>
  );
}

function ProjectLink({ url }: { url: string }) {
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className={LINK_CLASS}>
      Open in Linear
      <ExternalLink size={12} aria-hidden="true" />
    </a>
  );
}

function Running({ view }: { view: Extract<ExportStatusView, { kind: "running" }> }) {
  const progress = view.progress;
  const percent = progress ? progressPercent(progress) : 0;
  return (
    <section aria-label="Linear export" className="m-4 grid gap-1.5 border p-2.5 text-control">
      <div className="flex items-baseline justify-between gap-2">
        <b className="font-medium">Exporting to Linear…</b>
        {progress ? <span className="text-meta text-muted-foreground">{`${progress.done} / ${progress.total}`}</span> : null}
      </div>
      <div
        role="progressbar"
        aria-label="Export progress"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={percent}
        className="h-1.5 border"
      >
        <div className="h-full origin-left bg-foreground transition-transform duration-200" style={{ transform: `scaleX(${percent / 100})` }} />
      </div>
      {progress ? (
        <p role="status" className="truncate text-meta text-muted-foreground">
          {progressLine(progress)}
        </p>
      ) : null}
    </section>
  );
}

function Succeeded({ view }: { view: Extract<ExportStatusView, { kind: "succeeded" }> }) {
  return (
    <section aria-label="Linear export" className="m-4 grid gap-2 border p-2.5 text-control">
      <b className="font-medium text-success">Exported to Linear</b>
      <Counts created={view.created} updated={view.updated} links={view.links} />
      {view.projectUrl ? (
        <div>
          <ProjectLink url={view.projectUrl} />
        </div>
      ) : null}
    </section>
  );
}

function Failed({ ideaId, view }: { ideaId: string; view: Extract<ExportStatusView, { kind: "failed" }> }) {
  const exporter = useStartExport(ideaId);
  const cancelRun = useCancelRun();
  const runs = useRuns(ideaId);
  const { linearEnabled } = useFlags();
  const pathname = usePathname();
  const search = useSearchParams();
  const settingsHref = withSettingsTab(pathname, new URLSearchParams(search), "integrations");
  const autoRetryTriggered = useRef(false);
  const [cancelling, setCancelling] = useState(false);

  // Find the active run (if any)
  const activeRun = runs.data?.find((run) => isActiveStatus(run.status));

  // Auto-retry when the active run completes (if we previously got "already running")
  useEffect(() => {
    if (exporter.error === ALREADY_RUNNING_MESSAGE && !activeRun && !autoRetryTriggered.current) {
      autoRetryTriggered.current = true;
      setTimeout(() => exporter.start(), 0);
    }
    // Reset the trigger when error changes
    if (exporter.error !== ALREADY_RUNNING_MESSAGE) {
      autoRetryTriggered.current = false;
    }
  }, [exporter.error, activeRun, exporter]);

  const isAlreadyRunning = exporter.error === ALREADY_RUNNING_MESSAGE;

  const handleCancelAndRetry = async () => {
    if (!activeRun) return;
    setCancelling(true);
    try {
      await cancelRun.mutateAsync(activeRun.id);
      // Wait for the run to actually be cancelled (status becomes CANCELLED)
      // The runs query will refetch automatically; poll until cancelled or timeout
      let attempts = 0;
      const maxAttempts = 30; // 30 seconds max
      while (attempts < maxAttempts) {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        // Refetch runs to get latest status
        await runs.refetch();
        const updatedRun = runs.data?.find((r) => r.id === activeRun.id);
        if (updatedRun?.status === "cancelled") {
          break;
        }
        if (updatedRun?.status === "failed" || updatedRun?.status === "succeeded") {
          // Run ended some other way, we can proceed
          break;
        }
        attempts++;
      }
      // After cancelling (or timeout), start the export
      exporter.start();
    } catch {
      // Error will be shown by the exporter's error state
    } finally {
      setCancelling(false);
    }
  };

  return (
    <PaneBanner className="m-4 grid">
      <b className="font-medium">
        {view.reconnect ? "Linear needs to be reconnected." : "The export did not finish."}
      </b>
      <span className="text-meta">{view.message}</span>
      {view.created + view.updated + view.links > 0 ? (
        <Counts created={view.created} updated={view.updated} links={view.links} />
      ) : null}
      {view.failed.length > 0 ? (
        <ul className="grid gap-0.5 text-meta">
          {view.failed.map((item, index) => (
            <li key={`${index}:${item.kind}:${item.name}`} className="flex gap-1.5">
              <span className="text-muted-foreground">{item.kind}</span>
              <span className="min-w-0 flex-1 truncate">{item.name}</span>
              <span className="text-muted-foreground">{item.reason}</span>
            </li>
          ))}
        </ul>
      ) : null}
      {exporter.error ? <span className="text-meta text-destructive">{exporter.error}</span> : null}
      <div className="flex flex-wrap gap-1.5">
        {!linearEnabled ? (
          <Button type="button" size="sm" disabled>
            Coming soon
          </Button>
        ) : view.reconnect ? (
          <Link href={settingsHref} className={LINK_CLASS}>
            Reconnect Linear
          </Link>
        ) : (
          <Button type="button" size="sm" disabled={exporter.pending} onClick={exporter.start}>
            Retry export
          </Button>
          {view.projectUrl ? <ProjectLink url={view.projectUrl} /> : null}
        </div>
      ) : isAlreadyRunning && activeRun ? (
        <div className="flex flex-wrap gap-1.5 items-center">
          <span className="text-meta flex items-center gap-1">
            <Loader2 size={12} className="animate-spin" aria-hidden="true" />
            A run is in progress ({activeRun.status}). Waiting for it to complete…
          </span>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={cancelling || cancelRun.isPending}
            onClick={handleCancelAndRetry}
          >
            {cancelling || cancelRun.isPending ? (
              <>
                <Loader2 size={12} className="animate-spin mr-1" aria-hidden="true" />
                Cancelling…
              </>
            ) : (
              <>
                <XCircle size={12} aria-hidden="true" />
                Cancel run and retry
              </>
            )}
          </Button>
          </Button>
          {view.projectUrl ? <ProjectLink url={view.projectUrl} /> : null}
        </div>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {view.reconnect ? (
            <Link href={settingsHref} className={LINK_CLASS}>
              Reconnect Linear
            </Link>
          ) : (
            <Button
              type="button"
              size="sm"
              disabled={exporter.pending || isAlreadyRunning}
              onClick={exporter.start}
            >
              {isAlreadyRunning ? "Waiting for active run…" : "Retry export"}
            </Button>
          )}
          {exporter.error && !isAlreadyRunning ? (
            <span className="text-meta text-destructive self-center">{exporter.error}</span>
          ) : null}
          {view.projectUrl ? <ProjectLink url={view.projectUrl} /> : null}
        </div>
      )}
    </PaneBanner>
  );
}

/** The Plan pane's export block: progress while it runs, then the result (also after a reload). */
export function ExportStatus({ ideaId }: { ideaId: string }) {
  const live = useLiveExport(ideaId);
  const { summary } = useIdeaExport(ideaId);
  const view = exportStatusView(live, summary);
  if (view.kind === "idle") return null;
  if (view.kind === "running") return <Running view={view} />;
  if (view.kind === "succeeded") return <Succeeded view={view} />;
  return <Failed ideaId={ideaId} view={view} />;
}
