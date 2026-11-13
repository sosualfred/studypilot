import { cleanup, render, screen } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient } from "./lib/api";
import { createAppRouter } from "./lib/router";
import { ME, json, mockFetch } from "./test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderAt(path: string) {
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
  return router;
}

test("signed-in user sees the shell and home", async () => {
  mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/courses": () => json([]),
    "GET /api/academic-events": () => json([]),
  });
  renderAt("/");
  expect(await screen.findByText("a@example.com")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Sign out everywhere" }),
  ).toBeTruthy();
  expect(
    await screen.findByText("Nothing due in the next 14 days."),
  ).toBeTruthy();
  expect(screen.getByText("Google Calendar is not connected")).toBeTruthy();
});

test("guard redirects to /login with next on 401", async () => {
  mockFetch({
    "GET /api/me": () => json({ code: "unauthenticated", status: 401 }, 401),
  });
  const router = renderAt("/settings");
  const link = await screen.findByRole("link", { name: "Sign in with Google" });
  expect(router.state.location.pathname).toBe("/login");
  expect(router.state.location.search.next).toBe("/settings");
  expect(link.getAttribute("href")).toBe(
    "/api/auth/google/login?next=%2Fsettings",
  );
});

test.each([
  ["failed", "Sign-in failed. Try again."],
  ["not_allowed", "This Google account is not allowed."],
  ["something_new", "Sign-in failed. Try again."],
])("login shows a message for error=%s", async (error, message) => {
  mockFetch({});
  renderAt(`/login?error=${error}`);
  expect((await screen.findByRole("alert")).textContent).toBe(message);
});

test("login rejects an off-site next", async () => {
  mockFetch({});
  renderAt("/login?next=//evil.example");
  const link = await screen.findByRole("link", { name: "Sign in with Google" });
  expect(link.getAttribute("href")).toBe("/api/auth/google/login?next=%2F");
});
