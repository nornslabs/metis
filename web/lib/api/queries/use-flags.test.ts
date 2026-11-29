import { describe, expect, test } from "vitest";

import { FLAGS_POLL_INTERVAL_MS, flagsQueryOptions } from "./use-flags";

describe("flagsQueryOptions", () => {
  test("polls every 3 seconds while visible and on window focus", () => {
    expect(FLAGS_POLL_INTERVAL_MS).toBe(3000);
    const options = flagsQueryOptions("ws-1");
    expect(options.queryKey).toEqual(["flags", "ws-1"]);
    expect(options.refetchInterval).toBe(3000);
    expect(options.refetchIntervalInBackground).toBe(false);
    expect(options.refetchOnWindowFocus).toBe(true);
  });
});
