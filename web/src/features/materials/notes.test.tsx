import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { Citation, NoteOut, TopicNotesOut } from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, json, mockFetch } from "@/test-utils";
import { TopicNotes } from "./topic-notes";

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
  heading_path: ["Technical debt", "Interest"],
  bbox: [0.1, 0.2, 0.6, 0.5],
  text: "Interest is the extra effort each change costs.",
};

const SLIDE: Citation = {
  ...PAGE,
  chunk_id: "k2",
  material_id: "m2",
  material_title: "Week 4 deck",
  mime: "application/vnd.openxmlformats-officedocument.presentationml.presentation",
  page_no: null,
  slide_no: 7,
  heading_path: [],
  bbox: null,
  text: "Refactoring pays down the principal.",
};

const note = (id: string, fields: Partial<NoteOut> = {}): NoteOut => ({
  id,
  topic_id: "t1",
  detail: "short",
  status: "ready",
  error_code: null,
  paragraphs: [],
  created_at: "2026-11-13T20:00:00Z",
  ...fields,
});

const SHORT = note("n1", {
  paragraphs: [
    { text_md: "Debt grows with **interest**.", chunk_ids: ["k1", "k2"] },
    { text_md: "Pay it down by refactoring.", chunk_ids: ["k2"] },
  ],
});

function setup(
  responses: TopicNotesOut[],
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  let i = 0;
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/topics/t1/notes": () =>
      json(responses[Math.min(i++, responses.length - 1)]),
    ...extra,
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <TopicNotes topicId="t1" />
    </QueryClientProvider>,
  );
  const details = screen.getByText("Notes").closest("details")!;
  details.open = true;
  fireEvent(details, new Event("toggle"));
  return { calls, client };
}

const sent = (calls: Request[], method: string, path: string) =>
  calls.filter((c) => c.method === method && new URL(c.url).pathname === path);

test("writes the notes on request, then shows each paragraph with its sources", async () => {
  const { calls, client } = setup(
    [
      { notes: [], citations: [] },
      { notes: [note("n1", { status: "writing" })], citations: [] },
      { notes: [SHORT], citations: [PAGE, SLIDE] },
    ],
    {
      "POST /api/topics/t1/notes:generate": () =>
        json(note("n1", { status: "writing" }), 202),
    },
  );
  fireEvent.click(await screen.findByRole("button", { name: "Write notes" }));
  expect(await screen.findByText(/Writing notes/)).toBeTruthy();
  const [post] = sent(calls, "POST", "/api/topics/t1/notes:generate");
  expect(await post.json()).toEqual({ detail: "short" });
  expect(post.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);

  // NotesGenerated over SSE refetches it (lib/sse.ts).
  void client.invalidateQueries({ queryKey: [{ _id: "getTopicNotes" }] });
  await screen.findByText("interest");
  const sources = screen.getAllByRole("button", { name: /^Source / });
  expect(sources.map((b) => b.getAttribute("aria-label"))).toEqual([
    "Source 1: Week 3, page 4",
    "Source 2: Week 4 deck, slide 7",
    "Source 2: Week 4 deck, slide 7",
  ]);
});

test("a page citation opens the page with the passage outlined; a slide shows its text", async () => {
  setup([{ notes: [SHORT], citations: [PAGE, SLIDE] }]);
  fireEvent.click(
    await screen.findByRole("button", { name: "Source 1: Week 3, page 4" }),
  );
  const dialog = await screen.findByRole("dialog", { name: "Week 3, page 4" });
  const view = within(dialog);
  expect(view.getByText("Technical debt › Interest")).toBeTruthy();
  const img = view.getByRole("img", {
    name: "Week 3, page 4, the passage outlined",
  });
  expect(img.getAttribute("src")).toBe("/api/materials/m1/file?page=4");
  const box = view.getByTestId("passage-box");
  expect(box.style.left).toBe("10%");
  expect(box.style.top).toBe("20%");
  expect(box.style.width).toBe("50%");
  expect(box.style.height).toBe("30%");
  expect(view.getByText(PAGE.text)).toBeTruthy();
  expect(
    view.getByRole("link", { name: /Open the file/ }).getAttribute("href"),
  ).toBe("/api/materials/m1/file#page=4");
  fireEvent.click(view.getByRole("button", { name: "Close" }));

  const [slide] = await screen.findAllByRole("button", {
    name: "Source 2: Week 4 deck, slide 7",
  });
  fireEvent.click(slide);
  const deck = within(
    await screen.findByRole("dialog", { name: "Week 4 deck, slide 7" }),
  );
  expect(deck.queryByRole("img")).toBeNull();
  expect(deck.getByText(SLIDE.text)).toBeTruthy();
  expect(
    deck.getByRole("link", { name: /Open the file/ }).getAttribute("href"),
  ).toBe("/api/materials/m2/file");
});

test("more detail asks for the long notes; a failed one says why and can be retried", async () => {
  const long = note("n2", {
    detail: "long",
    status: "failed",
    error_code: "budget_exhausted",
  });
  const { calls } = setup(
    [
      { notes: [SHORT], citations: [PAGE, SLIDE] },
      { notes: [long, SHORT], citations: [PAGE, SLIDE] },
    ],
    {
      "POST /api/topics/t1/notes:generate": () =>
        json(note("n2", { detail: "long", status: "writing" }), 202),
    },
  );
  fireEvent.click(await screen.findByRole("button", { name: "More detail" }));
  expect(
    await screen.findByText("This month's AI budget for notes is spent."),
  ).toBeTruthy();
  const [post] = sent(calls, "POST", "/api/topics/t1/notes:generate");
  expect(await post.json()).toEqual({ detail: "long" });
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  await vi.waitFor(() =>
    expect(sent(calls, "POST", "/api/topics/t1/notes:generate")).toHaveLength(
      2,
    ),
  );
  // Back to the short notes, which stayed.
  fireEvent.click(screen.getByRole("button", { name: "Shorter" }));
  expect(await screen.findByText("Pay it down by refactoring.")).toBeTruthy();
});

test("a topic no material covers says so", async () => {
  setup([{ notes: [], citations: [] }], {
    "POST /api/topics/t1/notes:generate": () =>
      json(
        {
          status: 409,
          title: "Conflict",
          detail:
            "Notes are written from your materials, and none covers this topic yet.",
        },
        409,
      ),
  });
  fireEvent.click(await screen.findByRole("button", { name: "Write notes" }));
  expect(await screen.findByText(/none covers this topic yet/)).toBeTruthy();
});
