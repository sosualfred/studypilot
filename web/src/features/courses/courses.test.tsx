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
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { termOf, toLocal } from "@/lib/time";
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
  term: "2026-fall",
  title: "Advanced Programming",
  credits: "4.0",
  target_letter: "A-",
  ai_policy: "allowed",
  created_at: "2026-09-01T00:00:00Z",
};

function setup(
  courses: unknown[] = [COURSE],
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json(courses),
    ...extra,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  const router = createAppRouter(
    queryClient,
    createMemoryHistory({ initialEntries: ["/courses"] }),
  ); // the course rows link to /courses/$id
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return calls;
}

const type = (el: HTMLElement, value: string) =>
  fireEvent.change(el, { target: { value } });
const add = () =>
  fireEvent.click(screen.getByRole("button", { name: "Add course" }));
const posts = (calls: Request[]) => calls.filter((c) => c.method === "POST");

test("lists courses and shows an empty state", async () => {
  setup();
  expect(await screen.findByText(/SOEN 6441/)).toBeTruthy();
  expect(screen.getByText("4 credits · Target A-")).toBeTruthy();
  const link = screen.getByRole("link", { name: /SOEN 6441/ });
  expect(link.getAttribute("href")).toBe("/courses/c1"); // the grading page
  cleanup();
  setup([]);
  expect(await screen.findByText(/No courses yet/)).toBeTruthy();
});

test("rejects a bad term and zero credits without calling the API", async () => {
  const calls = setup([]);
  type(await screen.findByLabelText("Code"), "soen 6441");
  type(screen.getByLabelText(/^Term/), "fall 2026");
  type(screen.getByLabelText(/^Credits/), "0");
  add();
  expect(await screen.findByText(/Use YYYY-winter/)).toBeTruthy();
  expect(screen.getByText("Credits must be between 0.1 and 20")).toBeTruthy();
  expect(posts(calls)).toHaveLength(0);
  // The hint and the error describe the field.
  const term = screen.getByLabelText(/^Term/);
  expect(term.getAttribute("aria-invalid")).toBe("true");
  expect(term.getAttribute("aria-describedby")).toBe("term-hint term-error");
  expect(screen.getByLabelText("Code").getAttribute("aria-invalid")).toBeNull();
});

test("creates a course with the CSRF header", async () => {
  const calls = setup([], {
    "POST /api/courses": () => json(COURSE, 201),
  });
  type(await screen.findByLabelText("Code"), "soen 6441");
  type(screen.getByLabelText(/^Term/), "2026-fall");
  type(screen.getByLabelText(/^Credits/), "4.0");
  type(screen.getByLabelText(/^Target letter/), "A-");
  add();
  await waitFor(() => expect(posts(calls)).toHaveLength(1));
  const req = posts(calls)[0];
  expect(req.headers.get("X-CSRF-Token")).toBe("tok-123");
  expect(await req.json()).toEqual({
    code: "soen 6441",
    term: "2026-fall",
    credits: "4.0",
    target_letter: "A-",
  });
});

test("shows a form-level message on 409", async () => {
  setup([], {
    "POST /api/courses": () =>
      json({ status: 409, code: "conflict", title: "Conflict" }, 409),
  });
  type(await screen.findByLabelText("Code"), "SOEN 6441");
  type(screen.getByLabelText(/^Term/), "2026-fall");
  add();
  expect(
    await screen.findByText(
      "You already have this course for this term. Archived courses count too.",
    ),
  ).toBeTruthy();
});

test("maps 422 errors onto fields", async () => {
  setup([], {
    "POST /api/courses": () =>
      json(
        {
          status: 422,
          code: "validation_error",
          errors: [{ field: "body.code", message: "Bad code" }],
        },
        422,
      ),
  });
  type(await screen.findByLabelText("Code"), "X");
  type(screen.getByLabelText(/^Term/), "2026-fall");
  add();
  expect(await screen.findByText("Bad code")).toBeTruthy();
});

test("archive asks first, then calls the endpoint", async () => {
  const calls = setup([COURSE], {
    "DELETE /api/courses/c1": () => new Response(null, { status: 204 }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Archive SOEN 6441" }),
  );
  const dialog = await screen.findByRole("alertdialog");
  expect(
    within(dialog).getByText(/cannot be added again for Fall 2026/),
  ).toBeTruthy();
  expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
  fireEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
  await waitFor(() =>
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1),
  );
  expect(
    calls.filter((c) => c.method === "DELETE")[0].headers.get("X-CSRF-Token"),
  ).toBe("tok-123");
  expect(await screen.findByText("Archived SOEN 6441.")).toBeTruthy();
});

test("terms run newest first, though the API sorts them as text", async () => {
  // The API's order: "2026-winter" sorts above "2026-fall" as text.
  setup([
    { ...COURSE, id: "c2", code: "COMP 6481", term: "2026-winter" },
    COURSE,
    { ...COURSE, id: "c3", code: "SOEN 6011", term: "2025-fall" },
  ]);
  await screen.findByText("COMP 6481");
  expect(
    screen.getAllByRole("heading", { level: 2 }).map((h) => h.textContent),
  ).toEqual(["Fall 2026", "Winter 2026", "Fall 2025"]);
});

test("adding from New course closes the form and New course gets the focus", async () => {
  const OTHER = {
    ...COURSE,
    id: "c2",
    code: "COMP 6481",
    title: null,
    credits: null,
    target_letter: null,
  };
  const courses: unknown[] = [COURSE];
  setup(courses, {
    "POST /api/courses": () => {
      courses.push(OTHER); // the list refetch sees it
      return json(OTHER, 201);
    },
  });
  fireEvent.click(await screen.findByRole("button", { name: "New course" }));
  type(screen.getByLabelText("Code"), "comp 6481");
  add();
  expect(await screen.findByText("Added COMP 6481.")).toBeTruthy(); // the server's spelling
  expect(await screen.findByRole("link", { name: /COMP 6481/ })).toBeTruthy();
  expect(screen.queryByLabelText("Code")).toBeNull();
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "New course" }),
  );
});

test("a new user gets the form right away; later, New course opens it", async () => {
  setup([]);
  expect(await screen.findByText(/No courses yet/)).toBeTruthy();
  expect(screen.getByLabelText("Code")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "New course" })).toBeNull();
  // The term starts at the one in progress.
  expect((screen.getByLabelText(/^Term/) as HTMLInputElement).value).toBe(
    termOf(toLocal(Date.now(), ME.user.timezone).date),
  );
  cleanup();

  setup([COURSE]);
  expect(await screen.findByText("Fall 2026")).toBeTruthy(); // the term heading
  expect(screen.queryByLabelText("Code")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "New course" }));
  expect(document.activeElement).toBe(screen.getByLabelText("Code"));
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(screen.queryByLabelText("Code")).toBeNull();
  // The focus goes back to the button that opened the form.
  expect(document.activeElement).toBe(
    screen.getByRole("button", { name: "New course" }),
  );
});
