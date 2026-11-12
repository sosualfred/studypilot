import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import type { SemesterOverview } from "@studypilot/api-client";
import { configureApiClient } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const midterm = {
  id: "ev1",
  type: "midterm",
  title: "Midterm exam",
  when: "2027-02-20T23:00:00Z",
  all_day: false,
  weight_pct: "25.00",
} as const;

const OVERVIEW = {
  term: "2027-winter",
  starts_on: "2027-01-04",
  ends_on: "2027-04-30",
  timezone: "America/Toronto",
  weeks: [
    {
      number: 7,
      starts_on: "2027-02-15",
      courses: [
        {
          course_id: "c1",
          code: "SOEN 6441",
          weight_pct: "25.00",
          events: [midterm],
        },
      ],
    },
  ],
  courses: [
    {
      course_id: "c1",
      code: "SOEN 6441",
      weight_pct: "25.00",
      events: [midterm],
    },
  ],
} satisfies SemesterOverview;

test("shows the current term by week and course, and marks this week", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2027-02-17T15:00:00Z")); // a Wednesday in week 7
  const terms: (string | null)[] = [];
  mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/courses": () => json([]),
    "GET /api/semester-overview": (req) => {
      terms.push(new URL(req.url).searchParams.get("term"));
      return json(OVERVIEW);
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
          createMemoryHistory({ initialEntries: ["/plan"] }),
        )}
      />
    </QueryClientProvider>,
  );
  expect(await screen.findByText("Midterm exam")).toBeTruthy();
  expect(terms).toEqual(["2027-winter"]);
  expect(screen.getByText(/Week 7 · Feb 15, 2027/)).toBeTruthy();
  expect(screen.getByText("This week")).toBeTruthy();
  expect(screen.getByText("SOEN 6441 · 25%")).toBeTruthy();
  expect(screen.getByText(/Feb 20, 2027, 6:00/)).toBeTruthy();
});
