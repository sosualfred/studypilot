import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import type {
  CardRequestOut,
  Citation,
  CourseOut,
  DueCardsOut,
  FlashcardOut,
  TopicCardsOut,
} from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { DAY } from "@/lib/time";
import { ME, json, mockFetch } from "@/test-utils";
import { TopicCards } from "./topic-cards";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const PAGE: Citation = {
  chunk_id: "k1",
  material_id: "m1",
  material_title: "Week 3",
  mime: "application/pdf",
  page_no: 4,
  slide_no: null,
  heading_path: ["Technical debt"],
  bbox: [0.1, 0.2, 0.6, 0.5],
  text: "Technical debt is the cost of rework later.",
};

const COURSE: CourseOut = {
  id: "c1",
  code: "SOEN 6431",
  term: "2026-fall",
  title: null,
  credits: null,
  target_letter: null,
  ai_policy: "unspecified",
  created_at: "2026-11-01T00:00:00Z",
};

const card = (
  id: string,
  fields: Partial<FlashcardOut> = {},
): FlashcardOut => ({
  id,
  course_id: "c1",
  topic_id: "t1",
  card_type: "qa",
  front_md: `Front ${id}`,
  back_md: `Back ${id}`,
  chunk_ids: [],
  state: "new",
  due_at: "2026-11-13T20:00:00Z",
  last_review_at: null,
  suspended: false,
  created_at: "2026-11-13T20:00:00Z",
  ...fields,
});

const request = (
  status: CardRequestOut["status"],
  error_code: string | null = null,
): CardRequestOut => ({
  id: "r1",
  topic_id: "t1",
  status,
  error_code,
  created_at: "2026-11-13T20:00:00Z",
});

const due = (cards: FlashcardOut[], fields: Partial<DueCardsOut> = {}) => ({
  cards,
  due_count: cards.length,
  next_due_at: null,
  citations: [],
  ...fields,
});

const sent = (calls: Request[], method: string, path: string) =>
  calls.filter((c) => c.method === method && new URL(c.url).pathname === path);

function openFold(
  responses: TopicCardsOut[],
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  let i = 0;
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/topics/t1/flashcards": () =>
      json(responses[Math.min(i++, responses.length - 1)]),
    ...extra,
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TopicCards topicId="t1" />
    </QueryClientProvider>,
  );
  const details = screen.getByText("Flashcards").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  return { calls, client };
}

/** The review page through the app's router; the nav's due count asks with `limit=0`. */
function openReview(
  rounds: DueCardsOut[],
  extra: Parameters<typeof mockFetch>[0] = {},
  path = "/review",
) {
  let i = 0;
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/flashcards/due": (req) =>
      new URL(req.url).searchParams.get("limit") === "0"
        ? json(due([], { due_count: 2 }))
        : json(rounds[Math.min(i++, rounds.length - 1)]),
    "POST /api/flashcards/a/review": () => json(card("a")),
    "POST /api/flashcards/b/review": () => json(card("b")),
    ...extra,
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider
        router={createAppRouter(
          client,
          createMemoryHistory({ initialEntries: [path] }),
        )}
      />
    </QueryClientProvider>,
  );
  return { calls, client };
}

test("makes cards on request, then lists each with its source", async () => {
  const cloze = card("a", {
    card_type: "cloze",
    front_md: "Debt is the cost of ____ later.",
    back_md: "rework",
    chunk_ids: ["k1"],
  });
  const { calls, client } = openFold(
    [
      { request: null, cards: [], citations: [] },
      { request: request("making"), cards: [], citations: [] },
      { request: request("ready"), cards: [cloze], citations: [PAGE] },
    ],
    {
      "POST /api/topics/t1/flashcards:generate": () =>
        json(request("making"), 202),
    },
  );
  fireEvent.click(await screen.findByRole("button", { name: "Make cards" }));
  expect(await screen.findByText(/Making cards/)).toBeTruthy();
  const [post] = sent(calls, "POST", "/api/topics/t1/flashcards:generate");
  expect(post.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);

  // CardsCreated over SSE refetches it (lib/sse.ts).
  void client.invalidateQueries({ queryKey: [{ _id: "getTopicCards" }] });
  expect(await screen.findByText("rework")).toBeTruthy();
  expect(screen.getByText("Debt is the cost of ____ later.")).toBeTruthy();
  expect(screen.getByText("New")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Make more" })).toBeTruthy();
  fireEvent.click(
    screen.getByRole("button", { name: "Source: Week 3, page 4" }),
  );
  const dialog = await screen.findByRole("dialog", { name: "Week 3, page 4" });
  expect(within(dialog).getByText(PAGE.text)).toBeTruthy();
});

test("a failed request says why and can be tried again", async () => {
  const { calls } = openFold(
    [
      {
        request: request("failed", "budget_exhausted"),
        cards: [],
        citations: [],
      },
    ],
    {
      "POST /api/topics/t1/flashcards:generate": () =>
        json(request("making"), 202),
    },
  );
  expect(
    await screen.findByText("This month's AI budget for flashcards is spent."),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await vi.waitFor(() =>
    expect(
      sent(calls, "POST", "/api/topics/t1/flashcards:generate"),
    ).toHaveLength(1),
  );
});

test("cards can be written by hand, edited, suspended and deleted", async () => {
  const later = card("r", {
    state: "review",
    due_at: new Date(Date.now() + 3 * DAY + 60_000).toISOString(),
  });
  const { calls } = openFold(
    [{ request: null, cards: [card("a"), later], citations: [] }],
    {
      "POST /api/topics/t1/flashcards": () => json(card("b"), 201),
      "PATCH /api/flashcards/a": () => json(card("a")),
      "DELETE /api/flashcards/a": () => new Response(null, { status: 204 }),
    },
  );
  fireEvent.click(await screen.findByRole("button", { name: "Write a card" }));
  expect(screen.getByText("Due now")).toBeTruthy(); // card a, new
  expect(screen.getByText("Due in 3 days")).toBeTruthy();
  fireEvent.change(screen.getByLabelText("Front"), {
    target: { value: "What is debt?" },
  });
  fireEvent.change(screen.getByLabelText("Back"), {
    target: { value: "Rework later." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save card" }));
  await vi.waitFor(() =>
    expect(sent(calls, "POST", "/api/topics/t1/flashcards")).toHaveLength(1),
  );
  const [added] = sent(calls, "POST", "/api/topics/t1/flashcards");
  expect(await added.json()).toEqual({
    front_md: "What is debt?",
    back_md: "Rework later.",
  });

  fireEvent.click(
    await screen.findByRole("button", { name: "Suspend card 1" }),
  );
  await vi.waitFor(() =>
    expect(sent(calls, "PATCH", "/api/flashcards/a")).toHaveLength(1),
  );
  expect(await sent(calls, "PATCH", "/api/flashcards/a")[0].json()).toEqual({
    suspended: true,
  });

  fireEvent.click(screen.getByRole("button", { name: "Edit card 1" }));
  fireEvent.change(screen.getByLabelText("Back"), {
    target: { value: "The cost of rework." },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save card" }));
  await vi.waitFor(() =>
    expect(sent(calls, "PATCH", "/api/flashcards/a")).toHaveLength(2),
  );
  expect(await sent(calls, "PATCH", "/api/flashcards/a")[1].json()).toEqual({
    front_md: "Front a",
    back_md: "The cost of rework.",
  });

  fireEvent.click(await screen.findByRole("button", { name: "Delete card 1" }));
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  await vi.waitFor(() =>
    expect(sent(calls, "DELETE", "/api/flashcards/a")).toHaveLength(1),
  );
});

test("a review takes two taps: show the answer, then rate it", async () => {
  const a = card("a", { back_md: "Rework later.", chunk_ids: ["k1"] });
  const { calls } = openReview([
    due([a, card("b")], { citations: [PAGE] }),
    due([]),
  ]);
  expect(await screen.findByText("Front a")).toBeTruthy();
  expect(screen.getByText("Card 1 of 2 · SOEN 6431")).toBeTruthy();
  expect(screen.queryByText("Rework later.")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Show answer" }));
  expect(screen.getByText("Rework later.")).toBeTruthy();
  expect(
    screen.getByRole("button", { name: "Source: Week 3, page 4" }),
  ).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Good" }));
  expect(await screen.findByText("Front b")).toBeTruthy();
  await vi.waitFor(() =>
    expect(sent(calls, "POST", "/api/flashcards/a/review")).toHaveLength(1),
  );
  const [post] = sent(calls, "POST", "/api/flashcards/a/review");
  expect(post.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);
  const body = (await post.json()) as { rating: number; duration_ms: number };
  expect(body.rating).toBe(3);
  expect(body.duration_ms).toBeGreaterThanOrEqual(0);
});

test("Space shows the answer and 1 to 4 rate it; then the queue is checked again", async () => {
  const { calls } = openReview([due([card("a")]), due([])]);
  await screen.findByText("Front a");
  fireEvent.keyDown(window, { key: "1" }); // no rating before the answer shows
  fireEvent.keyDown(window, { key: " " });
  expect(screen.getByText("Back a")).toBeTruthy();
  fireEvent.keyDown(window, { key: "1" });
  expect(
    await screen.findByText("All caught up. You reviewed 1 card."),
  ).toBeTruthy();
  const posts = sent(calls, "POST", "/api/flashcards/a/review");
  expect(posts).toHaveLength(1);
  expect(((await posts[0].json()) as { rating: number }).rating).toBe(1);
  expect(
    screen.getByText(
      "No cards to review. Make cards from a topic on its course page.",
    ),
  ).toBeTruthy();
});

test("a refetch during a round leaves its queue alone; the next round takes it", async () => {
  const { client } = openReview([
    due([card("a"), card("b")]),
    due([card("c")]),
  ]);
  await screen.findByText("Front a");
  fireEvent.click(screen.getByRole("button", { name: "Show answer" }));
  fireEvent.click(screen.getByRole("button", { name: "Good" }));
  await screen.findByText("Front b");
  // CardReviewed over SSE refetches the due queue.
  await client.invalidateQueries({ queryKey: [{ _id: "getDueCards" }] });
  expect(screen.getByText("Front b")).toBeTruthy();
  fireEvent.click(screen.getByRole("button", { name: "Show answer" }));
  fireEvent.click(screen.getByRole("button", { name: "Easy" }));
  expect(await screen.findByText("Front c")).toBeTruthy();
  expect(screen.getByText("Card 1 of 1 · SOEN 6431")).toBeTruthy();
});

test("with nothing due, it says when the next card is", async () => {
  const next = new Date(Date.now() + 3 * DAY + 60_000).toISOString();
  openReview([due([], { next_due_at: next })]);
  expect(await screen.findByText("All caught up")).toBeTruthy();
  expect(screen.getByText("The next card is due in 3 days.")).toBeTruthy();
});
