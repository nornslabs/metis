"use client";

import { keyReadiness, type KeyReadiness } from "@/lib/keys/readiness";

import { useFlags } from "./use-flags";
import { useSettings } from "./use-settings";

const OPEN: KeyReadiness = { llmBlock: null, exaMissing: false };

/**
 * What the workspace's saved keys and kill switches allow. While settings load, or when they
 * fail to load, nothing is blocked and no banner shows: the server refuses a start anyway.
 */
export function useKeyGate(): KeyReadiness {
  const { data } = useSettings();
  const { llmEnabled } = useFlags();
  if (!llmEnabled) {
    return { llmBlock: null, exaMissing: data ? !data.keys.exa : false, llmDisabled: true };
  }
  return data ? keyReadiness(data.keys, llmEnabled) : OPEN;
}
