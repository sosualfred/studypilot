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
import type { SemesterOverview, UsageOut } from "@studypilot/api-client";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const OVERVIEW = {
  term: "2026-fall",
  starts_on: "2026-09-01",
  ends_on: "2026-12-31",
  timezone: "America/Toronto",
  weeks: [],
  courses: [],
} satisfies SemesterOverview;

const USAGE = {
  month: "2026-11",
  total: { feature: "_total", limit_usd: "25.00", spent_usd: "0" },
  features: [],
  models: [],
  recent_runs: [],
  credits: [],
} satisfies UsageOut;

function renderAt(path: string, extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([]),
    "GET /api/academic-events": () => json([]),
    "GET /api/semester-overview": () => json(OVERVIEW),
    "GET /api/usage": () => json(USAGE),
    ...extra,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createAppRouter(
    queryClient,
    createMemoryHistory({ initialEntries: [path] }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { calls, router };
}

const tabBar = async () =>
  (await screen.findByRole("button", { name: "More" })).closest("nav")!;

const openMore = async () => {
  fireEvent.keyDown(await screen.findByRole("button", { name: "More" }), {
    key: "Enter",
  });
  return screen.findByRole("menu");
};

test("phones get Home, Plan, Courses and Review tabs, and More", async () => {
  renderAt("/plan");
  const tabs = within(await tabBar()).getAllByRole("link");
  expect(tabs.map((t) => t.textContent)).toEqual([
    "Home",
    "Plan",
    "Courses",
    "Review",
  ]);
});

test("Review shows how many cards are due", async () => {
  const calls = renderAt("/plan", {
    "GET /api/flashcards/due": () =>
      json({ cards: [], due_count: 3, next_due_at: null, citations: [] }),
  }).calls;
  const links = await screen.findAllByRole("link", {
    name: "Review, 3 cards due",
  });
  expect(links).toHaveLength(2); // the sidebar and the tab bar
  const [ask] = calls.filter(
    (c) => new URL(c.url).pathname === "/api/flashcards/due",
  );
  expect(new URL(ask.url).searchParams.get("limit")).toBe("0");
});

test("the sidebar and the tab bar both mark the current page", async () => {
  renderAt("/plan");
  await screen.findByRole("heading", { level: 1, name: "Plan" });
  const plan = screen.getAllByRole("link", { name: "Plan" });
  expect(plan).toHaveLength(2);
  for (const link of plan)
    expect(link.getAttribute("aria-current")).toBe("page");
  for (const link of screen.getAllByRole("link", { name: "Home" })) {
    expect(link.getAttribute("aria-current")).toBeNull();
  }
});

test("More holds Usage, Settings and sign out, and is marked on those pages", async () => {
  renderAt("/usage");
  const more = await screen.findByRole("button", { name: "More" });
  await waitFor(() => expect(more.getAttribute("data-active")).toBe("true"));
  const menu = await openMore();
  const items = within(menu).getAllByRole("menuitem");
  expect(items.map((i) => i.textContent)).toEqual([
    "Usage",
    "Settings",
    "Sign out",
    "Sign out everywhere",
  ]);
  expect(items[0].getAttribute("aria-current")).toBe("page");
  expect(within(menu).getByText(ME.user.email)).toBeTruthy();
});

test("More is not marked on a tab's page", async () => {
  renderAt("/plan");
  const more = await screen.findByRole("button", { name: "More" });
  expect(more.getAttribute("data-active")).toBe("false");
});

test("sign out from More ends the session and opens the login page", async () => {
  const { calls, router } = renderAt("/", {
    "POST /api/auth/logout": () => new Response(null, { status: 204 }),
  });
  const menu = await openMore();
  fireEvent.click(within(menu).getByRole("menuitem", { name: "Sign out" }));
  await waitFor(() => expect(router.state.location.pathname).toBe("/login"));
  expect(
    calls.some(
      (c) =>
        c.method === "POST" && new URL(c.url).pathname === "/api/auth/logout",
    ),
  ).toBe(true);
});

test("the skip link moves focus to the page content", async () => {
  renderAt("/");
  await screen.findByRole("heading", { level: 1, name: "Home" });
  fireEvent.click(screen.getByRole("link", { name: "Skip to content" }));
  expect(document.activeElement).toBe(screen.getByRole("main"));
});

test.each([
  ["/plan", "Plan · StudyPilot"],
  ["/usage", "Usage · StudyPilot"],
  ["/login", "Sign in · StudyPilot"],
])("%s sets the document title", async (path, title) => {
  renderAt(path);
  await waitFor(() => expect(document.title).toBe(title));
});

test("an unknown path offers a way home", async () => {
  renderAt("/nope");
  expect(await screen.findByText("Page not found")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Go to Home" })).toBeTruthy();
});

test("a failed sign-in check shows the server's message and retries", async () => {
  let down = true;
  renderAt("/", {
    "GET /api/me": () =>
      down
        ? json(
            {
              status: 503,
              code: "upstream_unavailable",
              title: "Upstream unavailable",
              detail: "The database is restarting.",
            },
            503,
          )
        : json(ME),
  });
  expect(await screen.findByText("The database is restarting.")).toBeTruthy();
  down = false;
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  expect(await screen.findByText(ME.user.email)).toBeTruthy();
});
