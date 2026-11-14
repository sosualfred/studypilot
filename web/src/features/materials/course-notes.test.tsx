import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  RouterProvider,
  createMemoryHistory,
  createRootRoute,
  createRouter,
} from "@tanstack/react-router";
import type { Editor } from "@tiptap/react";
import type {
  Citation,
  CourseNotesOut,
  CourseOut,
  NoteOut,
  TopicOut,
} from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, json, mockFetch } from "@/test-utils";
import { CourseNotesPage } from "./course-notes";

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

const SEEDED: CourseNotesOut = {
  doc: null,
  version: 0,
  updated_at: null,
  seed: [
    {
      topic_id: "t1",
      name: "Technical debt",
      week: 3,
      paragraphs: [
        {
          text_md: "Debt grows with **interest**.",
          chunk_ids: ["k1"],
          links: [WIKI],
          from_student: false,
        },
      ],
    },
    { topic_id: "t2", name: "Testing", week: null, paragraphs: [] },
  ],
  citations: [PAGE],
};

/** A saved doc: a section per topic, mine under Technical debt. */
const SAVED: CourseNotesOut = {
  doc: {
    type: "doc",
    content: [
      {
        type: "heading",
        attrs: { level: 2, topicId: "t1" },
        content: [{ type: "text", text: "Week 3: Technical debt" }],
      },
      { type: "paragraph", content: [{ type: "text", text: "My notes." }] },
      {
        type: "heading",
        attrs: { level: 2, topicId: "t2" },
        content: [{ type: "text", text: "Testing" }],
      },
      { type: "paragraph", content: [{ type: "text", text: "Unit tests." }] },
    ],
  },
  version: 3,
  updated_at: "2026-11-14T10:00:00Z",
  seed: [],
  citations: [],
};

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

function setup(
  notes: CourseNotesOut,
  extra: Parameters<typeof mockFetch>[0] = {},
) {
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/courses/c1/topics": () => json(TOPICS),
    "GET /api/courses/c1/notes": () => json(notes),
    ...extra,
  });
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider
        router={createRouter({
          routeTree: createRootRoute({
            component: () => <CourseNotesPage courseId="c1" />,
          }),
          history: createMemoryHistory(),
        })}
      />
    </QueryClientProvider>,
  );
  return { calls, client };
}

const sent = (calls: Request[], method: string, path: string) =>
  calls.filter((c) => c.method === method && new URL(c.url).pathname === path);

/** The editor behind the doc (Tiptap puts it on its element). */
async function docEditor() {
  const el = await screen.findByRole("textbox", { name: "Course notes" });
  return (el as HTMLElement & { editor: Editor }).editor;
}

const SAVES = { timeout: 4000 }; // autosave waits 1.5 s after the last change

test("a new doc starts from the topics' notes, with chips that open their source", async () => {
  const opened = vi.fn();
  vi.stubGlobal("open", opened);
  const { calls } = setup(SEEDED, {
    "PUT /api/courses/c1/notes": () =>
      json({ version: 1, updated_at: "2026-11-14T10:00:00Z" }),
  });
  expect(
    await screen.findByRole("heading", { name: "SOEN 6441 notes" }),
  ).toBeTruthy();
  const doc = within(
    await screen.findByRole("textbox", { name: "Course notes" }),
  );
  expect(
    doc.getByRole("heading", { level: 2, name: "Week 3: Technical debt" }),
  ).toBeTruthy();
  expect(doc.getByRole("heading", { level: 2, name: "Testing" })).toBeTruthy();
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

  // Nothing is saved until the first change, which creates the doc.
  expect(sent(calls, "PUT", "/api/courses/c1/notes")).toHaveLength(0);
  (await docEditor()).commands.insertContent("Mine.");
  await vi.waitFor(
    () => expect(sent(calls, "PUT", "/api/courses/c1/notes")).toHaveLength(1),
    SAVES,
  );
  const [put] = sent(calls, "PUT", "/api/courses/c1/notes");
  const body = (await put.json()) as {
    version: number;
    doc: { content: { type: string; attrs?: Record<string, unknown> }[] };
  };
  expect(body.version).toBe(0);
  expect(body.doc.content[0]).toMatchObject({
    type: "heading",
    attrs: { level: 2, topicId: "t1" },
  });
  expect(put.headers.get("X-CSRF-Token")).toBe(ME.csrf_token);
  expect(await screen.findByText("Saved")).toBeTruthy();
});

test("a draft is asked for the section at the cursor and goes into it once inserted", async () => {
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
  const { calls, client } = setup(SAVED, {
    "POST /api/topics/t2/notes:generate": () => json(note(), 202),
    "GET /api/notes/n1": () =>
      json(
        reads++ === 0
          ? { note: note(), citations: [] }
          : { note: ready, citations: [SLIDE] },
      ),
    "PUT /api/courses/c1/notes": () =>
      json({ version: 4, updated_at: "2026-11-14T10:01:00Z" }),
  });
  const editor = await docEditor();
  // The cursor in the Testing heading: the draft goes after the heading, not into it.
  let at = 0;
  editor.state.doc.descendants((node, pos) => {
    if (node.text === "Testing") at = pos + 3;
  });
  editor.commands.setTextSelection(at);

  fireEvent.click(screen.getByRole("button", { name: "Draft with AI" }));
  const panel = within(
    screen.getByRole("complementary", { name: "Draft with AI" }),
  );
  expect((panel.getByLabelText("Topic") as HTMLSelectElement).value).toBe("t2");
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
    section: "Testing\n\nUnit tests.",
    own_content: "Tests should run fast.",
  });

  // NotesGenerated over SSE refetches it (lib/sse.ts).
  void client.invalidateQueries({ queryKey: [{ _id: "getNote" }] });
  expect(await panel.findByText("A unit test checks one unit.")).toBeTruthy();
  expect(panel.getByText("Your notes")).toBeTruthy();
  fireEvent.click(panel.getByRole("button", { name: "Insert" }));

  // At the cursor, in the Testing section, with its chip; then saved on version 3.
  const text = editor.state.doc.textBetween(
    0,
    editor.state.doc.content.size,
    "|",
  );
  expect(text).toMatch(
    /^Week 3: Technical debt\|My notes\.\|Testing\|A unit test checks one unit\..*\|Your notes say tests run fast\.\|Unit tests\.$/,
  );
  expect(
    within(screen.getByRole("textbox", { name: "Course notes" })).getByRole(
      "button",
      { name: "Source: Week 4 deck, slide 7" },
    ),
  ).toBeTruthy();
  await vi.waitFor(
    () => expect(sent(calls, "PUT", "/api/courses/c1/notes")).toHaveLength(1),
    SAVES,
  );
  const [put] = sent(calls, "PUT", "/api/courses/c1/notes");
  expect(((await put.json()) as { version: number }).version).toBe(3);
});

test("a stale save says so and stops; a failed draft says why", async () => {
  setup(SAVED, {
    "PUT /api/courses/c1/notes": () =>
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
