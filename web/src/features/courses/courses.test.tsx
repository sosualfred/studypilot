import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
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
  expect(screen.getByText(/4.0 credits/)).toBeTruthy();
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
    await screen.findByText("You already have this course for this term."),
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

test("archive confirms inline then calls the endpoint", async () => {
  const calls = setup([COURSE], {
    "DELETE /api/courses/c1": () => new Response(null, { status: 204 }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Archive SOEN 6441" }),
  );
  expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(0);
  fireEvent.click(screen.getByRole("button", { name: "Confirm archive" }));
  await waitFor(() =>
    expect(calls.filter((c) => c.method === "DELETE")).toHaveLength(1),
  );
  expect(
    calls.filter((c) => c.method === "DELETE")[0].headers.get("X-CSRF-Token"),
  ).toBe("tok-123");
});
