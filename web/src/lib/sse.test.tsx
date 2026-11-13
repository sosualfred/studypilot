import { cleanup, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient } from "./api";
import { createAppRouter } from "./router";
import {
  CAPTURE_DETAIL,
  FakeEventSource,
  ME,
  json,
  mockFetch,
} from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function renderHome(extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/courses": () => json([]),
    "GET /api/academic-events": () => json([]),
    ...extra,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/"] }),
        )}
      />
    </QueryClientProvider>,
  );
  return calls;
}

// Home's upcoming list; its "to review" list asks for candidates from the same endpoint.
const eventFetches = (calls: Request[]) =>
  calls.filter((c) => {
    const url = new URL(c.url);
    return (
      url.pathname === "/api/academic-events" &&
      url.searchParams.get("status") === "confirmed"
    );
  }).length;

const event = (type: string) => ({
  event_id: "ev1",
  type,
  aggregate_type: "capture",
  aggregate_id: "cap1",
  course_id: null,
});

test("a domain event refetches the queries it changes", async () => {
  const calls = renderHome();
  await screen.findByText("Nothing due in the next 14 days.");
  const before = eventFetches(calls);
  expect(FakeEventSource.last?.url).toBe("/api/events/stream");
  FakeEventSource.last!.emit(event("DeadlineConfirmed"));
  await waitFor(() => expect(eventFetches(calls)).toBe(before + 1));
});

test("a stream closed for good (a 502 on reconnect) reopens and refetches", async () => {
  const calls = renderHome();
  await screen.findByText("Nothing due in the next 14 days.");
  const first = FakeEventSource.last!;
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  first.readyState = FakeEventSource.CLOSED;
  first.onerror!();
  vi.advanceTimersByTime(10_000);
  vi.useRealTimers();
  const second = FakeEventSource.last!;
  expect(second).not.toBe(first);
  const before = eventFetches(calls);
  second.onopen!();
  await waitFor(() => expect(eventFetches(calls)).toBe(before + 1));
});

test("a failed capture shows a toast", async () => {
  renderHome();
  await screen.findByText("Nothing due in the next 14 days.");
  FakeEventSource.last!.emit(event("CaptureFailed"));
  expect(await screen.findByText("A capture could not be read.")).toBeTruthy();
});

test("a capture that found deadlines says how many, and one that found none stays quiet", async () => {
  const calls = renderHome({
    "GET /api/captures/cap1": () =>
      json({
        ...CAPTURE_DETAIL,
        status: "extracted",
        candidates: [
          { id: "e1", status: "candidate" },
          { id: "e2", status: "candidate" },
          { id: "e3", status: "rejected" },
        ],
      }),
    "GET /api/captures/cap2": () =>
      json({ ...CAPTURE_DETAIL, id: "cap2", status: "extracted" }),
  });
  await screen.findByText("Nothing due in the next 14 days.");
  FakeEventSource.last!.emit(event("DeadlineCaptured"));
  expect(await screen.findByText("2 new deadlines to review.")).toBeTruthy();
  FakeEventSource.last!.emit({
    ...event("DeadlineCaptured"),
    aggregate_id: "cap2",
  });
  await waitFor(() =>
    expect(
      calls.some((c) => new URL(c.url).pathname === "/api/captures/cap2"),
    ).toBe(true),
  );
  await new Promise((r) => setTimeout(r, 50));
  expect(screen.getAllByText(/to review\./)).toHaveLength(1);
});
