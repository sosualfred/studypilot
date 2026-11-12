import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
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

const EMPTY = {
  ...OVERVIEW,
  weeks: [],
  courses: [],
} satisfies SemesterOverview;

function renderPlan(
  overview: (req: Request) => Response,
  courses: unknown[] = [],
) {
  mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/courses": () => json(courses),
    "GET /api/semester-overview": overview,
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
}

test("shows the current term by week and course, and marks this week", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2027-02-17T15:00:00Z")); // a Wednesday in week 7
  const terms: (string | null)[] = [];
  renderPlan((req) => {
    terms.push(new URL(req.url).searchParams.get("term"));
    return json(OVERVIEW);
  });
  expect(await screen.findByText("Midterm exam")).toBeTruthy();
  expect(terms).toEqual(["2027-winter"]);
  expect(screen.getByText(/Week 7 · Feb 15, 2027/)).toBeTruthy();
  expect(screen.getByText("This week")).toBeTruthy();
  expect(screen.getByText("SOEN 6441 · 25%")).toBeTruthy();
  expect(screen.getByText(/Feb 20, 2027, 6:00/)).toBeTruthy();
  // The week heads its rows for screen readers.
  expect(
    screen.getByRole("rowheader", { name: /Week 7/ }).getAttribute("scope"),
  ).toBe("rowgroup");
});

test("an empty term says how to fill it, and another term can be picked", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2027-02-17T15:00:00Z"));
  const terms: (string | null)[] = [];
  renderPlan(
    (req) => {
      const term = new URL(req.url).searchParams.get("term");
      terms.push(term);
      return json(term === "2026-fall" ? OVERVIEW : EMPTY);
    },
    [{ id: "c1", code: "SOEN 6441", term: "2026-fall" }],
  );
  expect(
    await screen.findByText("Nothing confirmed for Winter 2027 yet."),
  ).toBeTruthy();
  expect(
    screen
      .getByRole("link", { name: "Capture deadlines" })
      .getAttribute("href"),
  ).toBe("/capture");
  const select = screen.getByLabelText("Term");
  await waitFor(() =>
    expect(
      within(select)
        .getAllByRole("option")
        .map((o) => o.textContent),
    ).toEqual(["Winter 2027", "Fall 2026"]),
  );
  fireEvent.change(select, { target: { value: "2026-fall" } });
  expect(await screen.findByText("Midterm exam")).toBeTruthy();
  expect(terms).toEqual(["2027-winter", "2026-fall"]);
});

test("a failed plan shows the server's message and retries", async () => {
  let down = true;
  renderPlan(() =>
    down
      ? json(
          {
            status: 503,
            code: "upstream_unavailable",
            title: "Upstream unavailable",
          },
          503,
        )
      : json(EMPTY),
  );
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not load the plan.");
  expect(alert.textContent).toContain("Upstream unavailable");
  down = false;
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(await screen.findByText(/Nothing confirmed for/)).toBeTruthy();
});
