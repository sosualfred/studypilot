import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import type { Editor } from "@tiptap/react";
import type {
  Citation,
  CourseOut,
  NoteOut,
  TopicNotesOut,
  TopicOut,
} from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(() => {
  configureApiClient();
  // jsdom has no layout; ProseMirror asks for rectangles when it scrolls the cursor into view.
  const rect = () => new DOMRect();
  Range.prototype.getBoundingClientRect = rect;
  Range.prototype.getClientRects = () =>
    ({
      length: 0,
      item: () => null,
      [Symbol.iterator]: [][Symbol.iterator],
    }) as unknown as DOMRectList;
  document.elementFromPoint = () => null;
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const COURSE = {
  id: "c1",
  code: "SOEN 6441",
  term: "2027-winter",
  title: null,
  credits: null,
  target_letter: null,
  ai_policy: "unknown",
  created_at: "2026-09-01T00:00:00Z",
} satisfies CourseOut;

const topic = (id: string, name: string, week: number | null): TopicOut => ({
  id,
  course_id: "c1",
  name,
  week,
  description: null,
  source: "outline",
  objectives: [],
});
const TOPICS = [topic("t1", "Technical debt", 3), topic("t2", "Testing", null)];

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
  text: "Tests check one unit.",
};
const WIKI = {
  url: "https://en.wikipedia.org/wiki/Technical_debt",
  title: "Technical debt - Wikipedia",
};

/** Technical debt's notes before their first save: its topic note to start from. */
const SEEDED: TopicNotesOut = {
  doc: null,
  version: 0,
  updated_at: null,
  seed: [
    {
      text_md: "Debt grows with **interest**.",
      chunk_ids: ["k1"],
      links: [WIKI],
      from_student: false,
    },
  ],
  citations: [PAGE],
};

const para = (text: string) => ({
  type: "paragraph",
  content: [{ type: "text", text }],
});

/** Saved notes: two paragraphs of mine. */
const saved = (first: string, second: string, version = 3): TopicNotesOut => ({
  doc: { type: "doc", content: [para(first), para(second)] },
  version,
  updated_at: "2026-11-14T10:00:00Z",
  seed: [],
  citations: [],
});

const note = (fields: Partial<NoteOut> = {}): NoteOut => ({
  id: "n1",
  topic_id: "t2",
  detail: "short",
  status: "writing",
  error_code: null,
  paragraphs: [],
  created_at: "2026-11-14T10:00:00Z",
  ...fields,
});

/** The notes page through the app's router, so a topic switch navigates. */
function setup(path: string, extra: Parameters<typeof mockFetch>[0]) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/courses/c1/topics": () => json(TOPICS),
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

const sent = (calls: Request[], method: string, path: string) =>
  calls.filter((c) => c.method === method && new URL(c.url).pathname === path);

/** The editor behind the open note (Tiptap puts it on its element). */
async function docEditor() {
  const el = await screen.findByRole("textbox", { name: "Topic notes" });
  return (el as HTMLElement & { editor: Editor }).editor;
}

const SAVES = { timeout: 4000 }; // autosave waits 1.5 s after the last change

test("a new note starts from its topic's note, with chips that open their source", async () => {
  const opened = vi.fn();
  vi.stubGlobal("open", opened);
  const { calls } = setup("/courses/c1/notes", {
    "GET /api/topics/t1/notes": () => json(SEEDED),
    "PUT /api/topics/t1/notes": () =>
      json({ version: 1, updated_at: "2026-11-14T10:00:00Z" }),
  });
  expect(
    await screen.findByRole("heading", { name: "SOEN 6441 notes" }),
  ).toBeTruthy();
  // No topic asked for: the first one opens.
  const picker = (await screen.findByLabelText("Topic")) as HTMLSelectElement;
  expect(picker.value).toBe("t1");
  expect([...picker.options].map((o) => o.text)).toEqual([
    "Week 3: Technical debt",
    "Testing",
  ]);
  const doc = within(
    await screen.findByRole("textbox", { name: "Topic notes" }),
  );
  expect(doc.getByText("interest").tagName).toBe("STRONG");

  // The passage opens in the viewer, outlined on its page.
  fireEvent.click(doc.getByRole("button", { name: "Source: Week 3, page 4" }));
  const dialog = within(
    await screen.findByRole("dialog", { name: "Week 3, page 4" }),
  );
  expect(dialog.getByTestId("passage-box").style.left).toBe("10%");
  expect(dialog.getByText(PAGE.text)).toBeTruthy();
  fireEvent.click(dialog.getByRole("button", { name: "Close" }));

  // A web page opens in a new tab.
  const web = doc.getByRole("button", { name: `Source: ${WIKI.title}` });
  expect(web.textContent).toBe("en.wikipedia.org");
  fireEvent.click(web);
  expect(opened).toHaveBeenCalledWith(
    WIKI.url,
    "_blank",
    "noopener,noreferrer",
  );

  // Nothing is saved until the first change, which creates the note.
  expect(sent(calls, "PUT", "/api/topics/t1/notes")).toHaveLength(0);
  (await docEditor()).commands.insertContent(" Mine.");
  await vi.waitFor(
    () => expect(sent(calls, "PUT", "/api/topics/t1/notes")).toHaveLength(1),
    SAVES,
  );
  const [put] = sent(calls, "PUT", "/api/topics/t1/notes");
  const body = (await put.json()) as {
    version: number;
    doc: { content: { type: string }[] };
  };
  expect(body.version).toBe(0);
  expect(body.doc.content.map((n) => n.type)).toEqual(["paragraph"]);
  expect(put.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);
  expect(await screen.findByText("Saved")).toBeTruthy();
});

test("a draft is asked with the note's text and goes in after the cursor's block", async () => {
  let reads = 0;
  const ready = note({
    status: "ready",
    paragraphs: [
      {
        text_md: "A unit test checks one unit.",
        chunk_ids: ["k2"],
        links: [],
        from_student: false,
      },
      {
        text_md: "Your notes say tests run fast.",
        chunk_ids: [],
        links: [],
        from_student: true,
      },
    ],
  });
  const { calls, client } = setup("/courses/c1/notes?topic=t2", {
    "GET /api/topics/t2/notes": () => json(saved("My notes.", "Unit tests.")),
    "POST /api/topics/t2/notes:generate": () => json(note(), 202),
    "GET /api/notes/n1": () =>
      json(
        reads++ === 0
          ? { note: note(), citations: [] }
          : { note: ready, citations: [SLIDE] },
      ),
    "PUT /api/topics/t2/notes": () =>
      json({ version: 4, updated_at: "2026-11-14T10:01:00Z" }),
  });
  const editor = await docEditor();
  expect((screen.getByLabelText("Topic") as HTMLSelectElement).value).toBe(
    "t2",
  );
  editor.commands.setTextSelection(3); // in "My notes."

  fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
  const panel = within(
    screen.getByRole("complementary", { name: "Draft with AI" }),
  );
  fireEvent.change(panel.getByLabelText("What should it write?"), {
    target: { value: "Explain unit tests" },
  });
  fireEvent.change(panel.getByLabelText("Your own content (optional)"), {
    target: { value: "Tests should run fast." },
  });
  fireEvent.click(panel.getByRole("button", { name: "More detail" }));
  fireEvent.click(panel.getByRole("button", { name: "Write draft" }));
  expect(await panel.findByText(/searching the web/)).toBeTruthy();
  const [post] = sent(calls, "POST", "/api/topics/t2/notes:generate");
  expect(await post.json()).toEqual({
    detail: "long",
    instruction: "Explain unit tests",
    section: "My notes.\n\nUnit tests.",
    own_content: "Tests should run fast.",
  });

  // NotesGenerated over SSE refetches it (lib/sse.ts).
  void client.invalidateQueries({ queryKey: [{ _id: "getNote" }] });
  expect(await panel.findByText("A unit test checks one unit.")).toBeTruthy();
  expect(panel.getByText("Your notes")).toBeTruthy();
  fireEvent.click(panel.getByRole("button", { name: "Insert" }));

  // After the paragraph with the cursor, with its chip; then saved on version 3.
  const text = editor.state.doc.textBetween(
    0,
    editor.state.doc.content.size,
    "|",
  );
  expect(text).toMatch(
    /^My notes\.\|A unit test checks one unit\..*\|Your notes say tests run fast\.\|Unit tests\.$/,
  );
  expect(
    within(screen.getByRole("textbox", { name: "Topic notes" })).getByRole(
      "button",
      { name: "Source: Week 4 deck, slide 7" },
    ),
  ).toBeTruthy();
  await vi.waitFor(
    () => expect(sent(calls, "PUT", "/api/topics/t2/notes")).toHaveLength(1),
    SAVES,
  );
  const [put] = sent(calls, "PUT", "/api/topics/t2/notes");
  expect(((await put.json()) as { version: number }).version).toBe(3);
});

test("each topic has its own note: a switch saves the open one and fetches the other", async () => {
  const { calls } = setup("/courses/c1/notes?topic=t1", {
    "GET /api/topics/t1/notes": () => json(saved("Debt notes.", "More.", 2)),
    "GET /api/topics/t2/notes": () => json(saved("Testing notes.", "More.", 5)),
    "PUT /api/topics/t1/notes": () =>
      json({ version: 3, updated_at: "2026-11-14T10:01:00Z" }),
  });
  (await docEditor()).commands.insertContent(" Mine.");
  const picker = screen.getByLabelText("Topic");
  fireEvent.change(picker, { target: { value: "t2" } });

  // Saved at once, not after the autosave's wait.
  await vi.waitFor(
    () => expect(sent(calls, "PUT", "/api/topics/t1/notes")).toHaveLength(1),
    { timeout: 1000 },
  );
  const [put] = sent(calls, "PUT", "/api/topics/t1/notes");
  expect(((await put.json()) as { version: number }).version).toBe(2);
  expect(
    await within(
      await screen.findByRole("textbox", { name: "Topic notes" }),
    ).findByText("Testing notes."),
  ).toBeTruthy();

  // Back to the first: fetched again, so it opens on the version just saved.
  fireEvent.change(screen.getByLabelText("Topic"), {
    target: { value: "t1" },
  });
  expect(await screen.findByText(/^Debt notes\./)).toBeTruthy();
  expect(sent(calls, "GET", "/api/topics/t1/notes")).toHaveLength(2);
});

test("a stale save says so and stops; a failed draft says why", async () => {
  setup("/courses/c1/notes?topic=t1", {
    "GET /api/topics/t1/notes": () => json(saved("Mine.", "More.")),
    "PUT /api/topics/t1/notes": () =>
      json(
        {
          status: 409,
          code: "version_conflict",
          title: "Changed elsewhere",
          detail: "These notes changed in another tab.",
        },
        409,
      ),
    "POST /api/topics/t1/notes:generate": () =>
      json(note({ topic_id: "t1" }), 202),
    "GET /api/notes/n1": () =>
      json({
        note: note({ status: "failed", error_code: "budget_exhausted" }),
        citations: [],
      }),
  });
  (await docEditor()).commands.insertContent("Edit in an old tab.");
  expect(
    await screen.findByText("These notes changed somewhere else", {}, SAVES),
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "Reload" })).toBeTruthy();
  expect(screen.getByText("Not saved")).toBeTruthy();

  fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
  fireEvent.click(screen.getByRole("button", { name: "Write draft" }));
  expect(
    await screen.findByText("This month's AI budget for notes is spent."),
  ).toBeTruthy();
  expect(screen.getByRole("button", { name: "Try again" })).toBeTruthy();
});
