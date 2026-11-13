import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import type {
  CourseOut,
  OutlineConfirmIn,
  OutlineOut,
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
  code: "SOEN 6431",
  term: "2026-fall",
  title: null,
  credits: null,
  target_letter: null,
  ai_policy: "unknown",
  created_at: "2026-09-01T00:00:00Z",
} satisfies CourseOut;

const RECEIVED = {
  id: "o1",
  course_id: "c1",
  status: "received",
  page_count: 3,
  error: null,
  created_at: "2026-11-12T15:00:00Z",
  review: null,
} satisfies OutlineOut;

const quoted = (quote: string) => ({ kind: "pdf" as const, page: 3, quote });
const dated = (title: string, type: "midterm" | "quiz", start: string) => ({
  type,
  title,
  start_at: start,
  end_at: null,
  due_at: null,
  all_day: false,
  timezone: "America/Toronto",
  location: null,
  weight_pct: null,
  ambiguity: null,
  source: quoted(title),
});

const EXTRACTED = {
  ...RECEIVED,
  status: "extracted",
  review: {
    course_code: "SOEN 6431",
    course_title: null,
    term: null,
    components: [
      {
        name: "Assignments",
        kind: "assignment",
        weight_pct: "20",
        item_count: 4,
        source: quoted("Assignments (4) 20%"),
      },
      {
        name: "Midterm",
        kind: "midterm",
        weight_pct: "30",
        source: quoted("Midterm 30%"),
      },
      {
        name: "Final exam",
        kind: "final",
        weight_pct: "45",
        source: quoted(""),
      },
    ],
    events: [
      dated("Midterm", "midterm", "2026-10-15T22:00:00Z"),
      dated("Quiz 1", "quiz", "2026-09-20T13:00:00Z"),
    ],
    topics: [
      { name: "Program slicing", week: 2, objectives: ["Slice a program"] },
      { name: "Refactoring", week: 3 },
    ],
    ai_policy_level: "limited",
    ai_policy_text: "GenAI levels are assigned per assessment.",
    letter_cutoffs: [{ letter: "A", min_pct: "85" }],
    allowed_aids: null,
    warnings: [
      "Weights add up to 95%, not 100%.",
      "No source quote for Final exam.",
    ],
  },
} satisfies OutlineOut;

// The course already has a Midterm, with results that must survive the save.
const EXISTING = {
  components: [
    {
      id: "k2",
      name: "midterm",
      kind: "midterm",
      weight_pct: "100.00",
      item_count: 1,
      drop_lowest: 0,
      is_bonus: false,
      notes: null,
    },
  ],
} as const;

function renderAt(path: string, extra: Parameters<typeof mockFetch>[0]) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/courses/c1/grading-scheme": () => json({ components: [] }),
    "GET /api/courses/c1/materials": () => json([]),
    "GET /api/academic-events": () => json([]),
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

const pick = (file: File) =>
  fireEvent.change(screen.getByLabelText("Outline file"), {
    target: { files: [file] },
  });
const posts = (calls: Request[]) => calls.filter((c) => c.method === "POST");

test("the course page uploads a PDF or Word outline and opens its review", async () => {
  const { calls, router } = renderAt("/courses/c1", {
    "POST /api/courses/c1/outline": () => json(RECEIVED, 202),
    "GET /api/outline-extractions/o1": () => json(RECEIVED),
  });
  await screen.findByText("Course outline");
  pick(new File(["x"], "outline.doc", { type: "application/msword" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Upload the outline as a PDF or a Word file (.docx).",
  );
  expect(posts(calls)).toEqual([]);

  pick(new File(["PK"], "Outline.docx"));
  await waitFor(() =>
    expect(router.state.location.pathname).toBe("/outlines/o1"),
  );
  await router.navigate({ to: "/courses/$id", params: { id: "c1" } });
  await screen.findByText("Course outline");
  pick(new File(["%PDF"], "outline.pdf", { type: "application/pdf" }));
  await waitFor(() => expect(posts(calls)).toHaveLength(2));
  const post = posts(calls)[0];
  expect(post.headers.get("content-type")).toContain("multipart/form-data");
  expect(post.headers.get("x-csrf-token")).toBe(ME.csrf_token);
  expect(await screen.findByText(/Reading the outline/)).toBeTruthy();
});

test("the review saves the edited outline and returns to the course", async () => {
  const { calls, router } = renderAt("/outlines/o1", {
    "GET /api/outline-extractions/o1": () => json(EXTRACTED),
    "GET /api/courses/c1/grading-scheme": () => json(EXISTING),
    "POST /api/outline-extractions/o1/confirm": () =>
      json({ ...EXTRACTED, status: "confirmed" }),
  });
  expect(
    await screen.findByText("No source quote for Final exam."),
  ).toBeTruthy();
  // Each component shows the outline's words under its row.
  expect(screen.getByText('"Midterm 30%" (page 3)')).toBeTruthy();
  const save = screen.getByRole("button", { name: "Save to course" });
  expect(screen.getByRole("status").textContent).toBe(
    "Weights add up to 95%, so 5% is missing.",
  );
  // The same gap shows under the rows, next to the weights.
  expect(
    screen.getAllByText("Weights add up to 95%, so 5% is missing."),
  ).toHaveLength(2);
  expect((save as HTMLButtonElement).disabled).toBe(true);

  fireEvent.change(screen.getAllByLabelText("Weight %")[2], {
    target: { value: "50" },
  });
  fireEvent.click(screen.getByRole("checkbox", { name: /Quiz 1/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /Refactoring/ }));
  fireEvent.click(screen.getByRole("checkbox", { name: /letter cutoffs/ }));
  expect((screen.getByLabelText("AI use") as HTMLSelectElement).value).toBe(
    "limited",
  );
  expect(screen.getByText("Weights add up to 100%.")).toBeTruthy();
  expect(
    screen.getByText(
      "Saves 3 components, 1 deadline and 1 topic to SOEN 6431.",
    ),
  ).toBeTruthy();
  fireEvent.click(save);

  await waitFor(() =>
    expect(router.state.location.pathname).toBe("/courses/c1"),
  );
  const body = (await posts(calls)[0].json()) as OutlineConfirmIn;
  expect(body.components.map((c) => [c.id, c.name, c.weight_pct])).toEqual([
    [null, "Assignments", "20"],
    ["k2", "Midterm", "30"], // matched by name, so its results stay
    [null, "Final exam", "50"],
  ]);
  expect(body.events?.map((e) => [e.title, e.start_at])).toEqual([
    ["Midterm", "2026-10-15T22:00:00Z"],
  ]);
  expect(body.topics?.map((t) => t.name)).toEqual(["Program slicing"]);
  expect(body).toMatchObject({
    ai_policy: "limited",
    ai_policy_text: "GenAI levels are assigned per assessment.",
    letter_cutoffs: null,
    allowed_aids: null,
  });
});

test("a server error on an event names the event", async () => {
  renderAt("/outlines/o1", {
    "GET /api/outline-extractions/o1": () =>
      json({
        ...EXTRACTED,
        review: {
          ...EXTRACTED.review,
          components: EXTRACTED.review.components.map((c) =>
            c.name === "Final exam" ? { ...c, weight_pct: "50" } : c,
          ),
        },
      }),
    "POST /api/outline-extractions/o1/confirm": () =>
      json(
        {
          code: "validation_error",
          errors: [
            { field: "events.1.end_at", message: "ends before it starts" },
          ],
        },
        422,
      ),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Save to course" }),
  );
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe(
      "Quiz 1: ends before it starts",
    ),
  );
});

test("a failed outline says why", async () => {
  renderAt("/outlines/o1", {
    "GET /api/outline-extractions/o1": () =>
      json({ ...RECEIVED, status: "failed", error: "budget_exhausted" }),
  });
  expect(
    await screen.findByText(/This month's AI budget is used up\./),
  ).toBeTruthy();
});
