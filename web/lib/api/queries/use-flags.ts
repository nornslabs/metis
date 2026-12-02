"use client";

import { useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api/client";
import { bodyOf } from "@/lib/api/result";
import { useWorkspaceId } from "@/lib/api/use-workspace-id";

import { queryKeys } from "./keys";

export const FLAGS_POLL_INTERVAL_MS = 1000;

export type RuntimeFlags = {
  readonly llmEnabled: boolean;
  readonly linearEnabled: boolean;
};

/** Query options for `GET /v1/flags`: polls every 1s while visible and on window focus. */
export function flagsQueryOptions(workspaceId: string | null) {
  return {
    queryKey: queryKeys.flags(workspaceId),
    queryFn: async () => bodyOf(await apiClient.GET("/v1/flags")),
    refetchInterval: FLAGS_POLL_INTERVAL_MS,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  } as const;
}

/**
 * Runtime kill-switch state for the current workspace (`GET /v1/flags`).
 * Fails open (`llmEnabled: true`) while loading or when unreachable.
 */
export function useFlags(): RuntimeFlags {
  const workspaceId = useWorkspaceId();
  const { data } = useQuery(flagsQueryOptions(workspaceId));
  return {
    llmEnabled: data?.llm_enabled ?? true,
    linearEnabled: data?.linear_enabled ?? true,
  };
}
