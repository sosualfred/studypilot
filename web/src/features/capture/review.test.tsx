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
import type { CandidateOut } from "@studypilot/api-client";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { CAPTURE_DETAIL, ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const candidate = (over: Partial<CandidateOut> = {}): CandidateOut => ({
  id: "e1",
  status: "candidate",
  type: "midterm",
  title: "Midterm exam",
  course_id: null,
  start_at: "2027-02-20T23:00:00Z", // 18:00 EST
  end_at: "2027-02-21T01:00:00Z", // 20:00 EST
  due_at: null,
  all_day: false,
  timezone: "America/Toronto",
  location: "H-110",
  weight_pct: "25.00",
  source: {
    kind: "image",
    bbox: [0.1, 0.4, 0.9, 0.47],
    quote: "Midterm Feb 20, 6-8pm, H-110 (25%)",
  },
  field_confidence: { type: 0.98, title: 0.95, start: 0.93, end: 0.9 },
  ambiguity: null,
  possible_duplicate_of: null,
  supersedes_id: null,
  ...over,
});

const CONFIRM = "POST /api/captures/cap1/confirm";

function renderReview(
  candidates: CandidateOut[],
  handlers: Parameters<typeof mockFetch>[0] = {},
) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([]),
    "GET /api/captures/cap1": () =>
      json({ ...CAPTURE_DETAIL, status: "extracted", candidates }),
    [CONFIRM]: () => json({ confirmed: ["e1"], rejected: [], merged: [] }),
    ...handlers,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/capture/cap1"] }),
        )}
      />
    </QueryClientProvider>,
  );
  return calls;
}

const card = async (n: number) =>
  within(await screen.findByRole("group", { name: `Candidate ${n}` }));
const type = (el: HTMLElement, value: string) =>
  fireEvent.change(el, { target: { value } });
const confirms = (calls: Request[]) =>
  calls.filter((c) => `${c.method} ${new URL(c.url).pathname}` === CONFIRM);

test.each([
  ["End time", "17:00", "End must be after start."],
  ["Weight %", "120", "Weight must be from 0 to 100."],
  ["Start", "", "Add a due date or a start date."],
])("blocks confirm when %s is %j", async (label, value, message) => {
  const calls = renderReview([candidate()]);
  const c = await card(1);
  type(c.getByLabelText(label), value);
  if (label === "Start") type(c.getByLabelText("End"), "");
  fireEvent.click(c.getByRole("button", { name: "Confirm" }));
  expect((await c.findByRole("alert")).textContent).toBe(message);
  expect(confirms(calls)).toHaveLength(0);
});

test("confirm sends the edited fields in UTC with the CSRF header", async () => {
  let confirmed = false;
  const calls = renderReview([candidate()], {
    "GET /api/captures/cap1": () =>
      json({
        ...CAPTURE_DETAIL,
        status: "extracted",
        candidates: [
          candidate({ status: confirmed ? "confirmed" : "candidate" }),
        ],
      }),
    [CONFIRM]: () => {
      confirmed = true;
      return json({ confirmed: ["e1"], rejected: [], merged: [] });
    },
  });
  const c = await card(1);
  type(c.getByLabelText("Title"), "Midterm 1");
  type(c.getByLabelText("Start time"), "19:00");
  fireEvent.click(c.getByRole("button", { name: "Confirm" }));
  await waitFor(() => expect(confirms(calls)).toHaveLength(1));
  const sent = confirms(calls)[0];
  expect(sent.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);
  expect(await sent.json()).toEqual({
    decisions: [
      {
        candidate_id: "e1",
        action: "confirm",
        fields: {
          type: "midterm",
          title: "Midterm 1",
          course_id: null,
          start_at: "2027-02-21T00:00:00Z",
          end_at: "2027-02-21T01:00:00Z",
          due_at: null,
          all_day: false,
          location: "H-110",
          weight_pct: "25.00",
        },
      },
    ],
  });
  expect(await screen.findByText("All reviewed")).toBeTruthy();
});

test("confirm all sends only high-confidence candidates, and low confidence is amber", async () => {
  const calls = renderReview([
    candidate(),
    candidate({ id: "e2", field_confidence: { title: 0.95, weight_pct: 0.6 } }),
    candidate({ id: "e3", ambiguity: "time not stated" }),
  ]);
  const second = await card(2);
  const weight = second.getByText("60%").closest("[data-slot=badge]");
  expect(weight?.getAttribute("data-low")).toBe("true");
  expect(screen.getByText("Check: time not stated")).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "Confirm 1 high-confidence" }),
  );
  await waitFor(() => expect(confirms(calls)).toHaveLength(1));
  const body = (await confirms(calls)[0].json()) as {
    decisions: { candidate_id: string }[];
  };
  expect(body.decisions.map((d) => d.candidate_id)).toEqual(["e1"]);
});

test("a possible duplicate names the existing event and merges edits into it", async () => {
  const calls = renderReview([candidate({ possible_duplicate_of: "ev9" })], {
    "GET /api/academic-events": () =>
      json([
        { ...candidate({ id: "ev9", title: "Midterm" }), status: "confirmed" },
      ]),
  });
  const c = await card(1);
  expect(
    await c.findByText(/Looks like "Midterm" on Feb 20, 2027/),
  ).toBeTruthy();
  type(c.getByLabelText("Location"), "H-937");
  fireEvent.click(c.getByRole("button", { name: "Merge" }));
  await waitFor(() => expect(confirms(calls)).toHaveLength(1));
  // The target keeps its own title, so none is sent.
  expect(await confirms(calls)[0].json()).toEqual({
    decisions: [
      {
        candidate_id: "e1",
        action: "merge",
        target_event_id: "ev9",
        fields: {
          type: "midterm",
          course_id: null,
          start_at: "2027-02-20T23:00:00Z",
          end_at: "2027-02-21T01:00:00Z",
          due_at: null,
          all_day: false,
          location: "H-937",
          weight_pct: "25.00",
        },
      },
    ],
  });
});

test("each card leads with a summary and the quote; only uncertain ones open their fields", async () => {
  renderReview([
    candidate(),
    candidate({ id: "e2", field_confidence: { title: 0.95, weight_pct: 0.6 } }),
  ]);
  const first = await card(1);
  expect(
    first.getByText(/^Midterm · .*Feb 20.* · No course · H-110 · 25%$/),
  ).toBeTruthy();
  expect(first.getByText("Midterm Feb 20, 6-8pm, H-110 (25%)")).toBeTruthy();
  const fields = (c: Awaited<ReturnType<typeof card>>) =>
    c.getByText("Edit details").closest("details")!;
  expect(fields(first).open).toBe(false);
  const second = await card(2);
  expect(second.getByText("Check weight")).toBeTruthy();
  expect(fields(second).open).toBe(true);

  // A blocked confirm opens the fields, so the error is in view.
  type(first.getByLabelText("Title"), "");
  fireEvent.click(first.getByRole("button", { name: "Confirm" }));
  expect((await first.findByRole("alert")).textContent).toBe("Add a title.");
  expect(fields(first).open).toBe(true);
});

test("discard sends a reject and the card says Discarded", async () => {
  const calls = renderReview([candidate()], {
    [CONFIRM]: () => json({ confirmed: [], rejected: ["e1"], merged: [] }),
  });
  fireEvent.click((await card(1)).getByRole("button", { name: "Discard" }));
  await waitFor(() => expect(confirms(calls)).toHaveLength(1));
  expect(await confirms(calls)[0].json()).toEqual({
    decisions: [{ candidate_id: "e1", action: "reject" }],
  });
  expect(await screen.findByText("Discarded")).toBeTruthy();
});

test("the source shows a box per candidate that selects its card", async () => {
  renderReview([candidate()]);
  const box = await screen.findByRole("button", {
    name: "Show candidate 1: Midterm exam",
  });
  expect(box.style.left).toBe("10%");
  expect(box.style.top).toBe("40%");
  fireEvent.click(box);
  expect(
    (await screen.findByRole("group", { name: "Candidate 1" })).className,
  ).toContain("ring-primary");
});
