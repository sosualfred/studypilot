import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, json, mockFetch } from "@/test-utils";
import { CalendarSection } from "./calendar-section";
import type { CalendarResult } from "./results";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

function setup(
  status: string,
  result?: CalendarResult,
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/calendar/status": () =>
      json({
        status,
        study_calendar_id: status === "active" ? "cal-42" : null,
        busy_calendar_ids: [],
        last_synced_at: null,
      }),
    ...extra,
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <CalendarSection result={result} />
    </QueryClientProvider>,
  );
  return calls;
}

test("not connected shows a connect link", async () => {
  setup("not_connected");
  expect(await screen.findByText("Not connected")).toBeTruthy();
  const link = screen.getByRole("link", { name: "Connect Google Calendar" });
  expect(link.getAttribute("href")).toBe("/api/calendar/connect");
  expect(screen.queryByRole("button", { name: "Disconnect" })).toBeNull();
});

test("active shows the study calendar and a disconnect button", async () => {
  setup("active");
  expect(await screen.findByText("Connected")).toBeTruthy();
  expect(screen.getByText(/cal-42/)).toBeTruthy();
  expect(screen.queryByRole("link")).toBeNull();
});

test("needs_reconnect offers reconnect", async () => {
  setup("needs_reconnect");
  expect(await screen.findByText("Needs reconnecting")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Reconnect Google Calendar" }),
  ).toBeTruthy();
});

test("revoked shows Disconnected and offers reconnect", async () => {
  setup("revoked");
  expect(await screen.findByText("Disconnected")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Reconnect Google Calendar" }),
  ).toBeTruthy();
});

test("disconnect sends POST with the CSRF header", async () => {
  const calls = setup("active", undefined, {
    "POST /api/calendar/disconnect": () => new Response(null, { status: 204 }),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Disconnect" }));
  await waitFor(() =>
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(1),
  );
  expect(
    calls.filter((c) => c.method === "POST")[0].headers.get("X-CSRF-Token"),
  ).toBe("tok-123");
});

test("a failed status shows the server's message and retries", async () => {
  let down = true;
  setup("active", undefined, {
    "GET /api/calendar/status": () =>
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
        : json({ ...ME.calendar, status: "active" }),
  });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not load calendar status.");
  expect(alert.textContent).toContain("The database is restarting.");
  down = false;
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("Connected")).toBeTruthy();
});

test.each([
  ["connected", "Calendar connected."],
  ["missing_scopes", "Allow both calendar permissions to connect."],
  ["failed", "Could not connect the calendar. Try again."],
] as const)("shows the %s message", async (result, message) => {
  setup("not_connected", result);
  expect(await screen.findByText(message)).toBeTruthy();
});
