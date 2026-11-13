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
import type {
  ComponentKind,
  CourseOut,
  GradingSchemeOut,
  ProjectionOut,
} from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const COURSE = {
  id: "c1",
  code: "SOEN 6441",
  term: "2027-winter",
  title: null,
  credits: null,
  target_letter: "A-",
  ai_policy: "unknown",
  created_at: "2026-09-01T00:00:00Z",
} satisfies CourseOut;

const component = (
  id: string,
  name: string,
  kind: ComponentKind,
  weight: string,
  items = 1,
) => ({
  id,
  name,
  kind,
  weight_pct: weight,
  item_count: items,
  drop_lowest: 0,
  is_bonus: false,
  notes: null,
});

const SCHEME = {
  components: [
    component("k1", "Assignments", "assignment", "30.00", 3),
    component("k2", "Midterm", "midterm", "30.00"),
    component("k3", "Final", "final", "40.00"),
  ],
} satisfies GradingSchemeOut;

// Golden case A (ALGORITHMS.md section 2), as the API returns it.
const PROJECTION = {
  cutoffs: [
    { letter: "A+", min_pct: "90" },
    { letter: "A-", min_pct: "80" },
  ],
  cutoffs_assumed: true,
  rounding_rule: "none",
  components: [],
  locked_in: "38.00",
  bonus: "0.00",
  graded_weight: "50.00",
  current_average_pct: "76.00",
  remaining_weight: "50.00",
  max_total: "88.00",
  projected_total: "76.90",
  projected_letter: "B",
  letters: [
    {
      letter: "A+",
      min_pct: "90",
      status: "not_reachable",
      needed_pct: "104.00",
      formula: "(90.00 - 38.00) / 50.00 = 104.00%",
    },
    {
      letter: "A-",
      min_pct: "80",
      status: "reachable",
      needed_pct: "84.00",
      formula: "(80.00 - 38.00) / 50.00 = 84.00%",
    },
  ],
  target: {
    letter: "A-",
    min_pct: "80",
    component_id: "k3",
    assume: "current",
    assume_pct: null,
    status: "reachable",
    needed_pct: "83.75",
    formula: "(80.00 - 38.00 - 8.50) / 40.00 = 83.75%",
  },
} satisfies ProjectionOut;

/** The scheme editor's live message; the topic map has its own status while it loads. */
const schemeStatus = () =>
  within(screen.getByRole("region", { name: "Grading scheme" })).getByRole(
    "status",
  );

function setup(
  scheme: GradingSchemeOut,
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/courses/c1/grading-scheme": () => json(scheme),
    "GET /api/courses/c1/results": () => json([]),
    "GET /api/courses/c1/projection": () => json(PROJECTION),
    "GET /api/courses/c1/materials": () => json([]),
    "GET /api/courses/c1/topics": () => json([]),
    "GET /api/courses/c1/topic-coverage": () =>
      json({ chunk_count: 0, tagged_count: 0, topics: [], untagged: [] }),
    "GET /api/academic-events": () => json([]),
    ...extra,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  // Through the router: the page links back to the course list.
  const router = createAppRouter(
    queryClient,
    createMemoryHistory({ initialEntries: ["/courses/c1"] }),
  );
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return calls;
}

const type = (el: HTMLElement, value: string) =>
  fireEvent.change(el, { target: { value } });

test("the save is blocked until the weights add up to 100, then the scheme is PUT", async () => {
  const calls = setup(
    { components: [] },
    { "PUT /api/courses/c1/grading-scheme": () => json(SCHEME) },
  );
  const name = await screen.findByLabelText("Name");
  // A blank row is not an error before anything is typed.
  expect(screen.queryByText("Name is required.")).toBeNull();
  type(name, "Exams");
  type(screen.getByLabelText("Weight %"), "60");
  const save = screen.getByRole("button", { name: "Save scheme" });
  expect(schemeStatus().textContent).toBe(
    "Weights add up to 60%, so 40% is missing.",
  );
  expect((save as HTMLButtonElement).disabled).toBe(true);

  fireEvent.click(screen.getByRole("button", { name: "Add component" }));
  type(screen.getAllByLabelText("Name")[1], "Final");
  type(screen.getAllByLabelText("Weight %")[1], "40");
  type(screen.getAllByLabelText("Kind")[1], "final");
  expect((save as HTMLButtonElement).disabled).toBe(false);
  // A blank row is ignored: Save stays on, and the row is not sent.
  fireEvent.click(screen.getByRole("button", { name: "Add component" }));
  expect((save as HTMLButtonElement).disabled).toBe(false);
  fireEvent.click(save);

  await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
  const put = calls.find((c) => c.method === "PUT")!;
  expect(put.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);
  const body = (await put.json()) as {
    components: { name: string; kind: string; weight_pct: string }[];
  };
  expect(body.components.map((c) => [c.name, c.kind, c.weight_pct])).toEqual([
    ["Exams", "assignment", "60"],
    ["Final", "final", "40"],
  ]);
});

test("the server's weight message and row errors are shown", async () => {
  setup(SCHEME, {
    "PUT /api/courses/c1/grading-scheme": () =>
      json(
        {
          code: "validation_error",
          errors: [
            {
              field: "components.0.item_count",
              message: "item 3 has a result, so keep at least that many",
            },
          ],
        },
        422,
      ),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Save scheme" }));
  expect(await screen.findByText(/item 3 has a result/)).toBeTruthy();
  expect(schemeStatus().textContent).toBe("Fix the rows marked below.");
});

test("what do I need: assumed cutoffs, per-letter needs, formulas and the final", async () => {
  setup(SCHEME);
  expect(
    await screen.findByText("Cutoffs assumed: institution default"),
  ).toBeTruthy();
  expect(screen.getByText("Reachable: 84.00%")).toBeTruthy();
  expect(screen.getByText("Not reachable: 104.00%")).toBeTruthy();
  expect(screen.getByText("(80.00 - 38.00) / 50.00 = 84.00%")).toBeTruthy();
  expect(screen.getByText(/For A- you need 83.75% on Final\./)).toBeTruthy();
  expect(screen.getByText(/you finish at 76.90 \(B\)/)).toBeTruthy();
});

test("records a result and refuses a score above the maximum", async () => {
  const calls = setup(SCHEME, {
    "POST /api/courses/c1/results": () =>
      json(
        {
          id: "r1",
          component_id: "k2",
          item_index: 1,
          item_label: null,
          score: "70.000",
          max_score: "100.000",
          source: "manual",
          recorded_at: "2026-11-12T00:00:00Z",
        },
        201,
      ),
  });
  type(await screen.findByLabelText("Component"), "k2");
  type(screen.getByLabelText("Score"), "120");
  fireEvent.click(screen.getByRole("button", { name: "Record result" }));
  expect(
    await screen.findByText("The score can be at most the maximum."),
  ).toBeTruthy();
  expect(calls.some((c) => c.method === "POST")).toBe(false);

  type(screen.getByLabelText("Score"), "70");
  fireEvent.click(screen.getByRole("button", { name: "Record result" }));
  await waitFor(() =>
    expect(calls.some((c) => c.method === "POST")).toBe(true),
  );
  const post = calls.find((c) => c.method === "POST")!;
  expect(await post.json()).toEqual({
    component_id: "k2",
    item_index: 1,
    score: "70",
    max_score: "100",
  });
});
