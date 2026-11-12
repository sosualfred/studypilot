import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import type { UsageOut } from "@studypilot/api-client";
import { configureApiClient } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const USAGE = {
  month: "2026-11",
  total: { feature: "_total", limit_usd: "25.00", spent_usd: "6.412300" },
  features: [
    { feature: "capture", limit_usd: "2.00", spent_usd: "1.710000" },
    { feature: "grading", limit_usd: "3.00", spent_usd: "3.050000" },
    { feature: "tutor", limit_usd: "1.50", spent_usd: "0.000000" },
  ],
  recent_runs: [],
} satisfies UsageOut;

test("budget bars turn amber at 80% and red past the limit", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-30T23:30:00Z"));
  const months: (string | null)[] = [];
  mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/usage": (req) => {
      months.push(new URL(req.url).searchParams.get("month"));
      return json(USAGE);
    },
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/usage"] }),
        )}
      />
    </QueryClientProvider>,
  );
  const bar = async (name: string) =>
    (await screen.findByRole("progressbar", { name })).firstElementChild!;
  expect((await bar("capture")).className).toContain("bg-amber-500");
  expect((await bar("grading")).className).toContain("bg-destructive");
  expect((await bar("tutor")).className).toContain("bg-primary");
  expect(screen.getByText("$1.71 of $2.00")).toBeTruthy();
  expect(months).toEqual(["2026-11"]); // the UTC month, not Toronto's
});
