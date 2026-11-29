import { describe, expect, test } from "vitest";

import { FLAGS_POLL_INTERVAL_MS, flagsQueryOptions } from "./use-flags";

describe("flagsQueryOptions", () => {
  test("polls every 1 second while visible and on window focus", () => {
    expect(FLAGS_POLL_INTERVAL_MS).toBe(1000);
    const options = flagsQueryOptions("ws-1");
    expect(options.queryKey).toEqual(["flags", "ws-1"]);
    expect(options.refetchInterval).toBe(1000);
    expect(options.refetchIntervalInBackground).toBe(false);
    expect(options.refetchOnWindowFocus).toBe(true);
  });
});
