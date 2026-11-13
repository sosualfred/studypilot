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
import type { AcademicEventOut, CourseOut } from "@studypilot/api-client";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { CAPTURE, CAPTURE_DETAIL, ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const COURSE = {
  id: "c1",
  code: "SOEN 6431",
  term: "2026-fall",
  title: "Comprehension and maintenance",
  credits: null,
  target_letter: null,
  ai_policy: "unknown",
  created_at: "2026-09-01T00:00:00Z",
} satisfies CourseOut;

const event = (over: Partial<AcademicEventOut>): AcademicEventOut => ({
  id: "ev",
  status: "confirmed",
  type: "assignment",
  title: "Deliverable 2",
  course_id: "c1",
  start_at: null,
  end_at: null,
  due_at: "2026-11-16T04:59:00Z",
  all_day: false,
  timezone: "America/Toronto",
  location: null,
  weight_pct: null,
  source: { kind: "text" },
  field_confidence: {},
  ambiguity: null,
  possible_duplicate_of: null,
  supersedes_id: null,
  capture_id: null,
  version: 1,
  confirmed_at: null,
  ...over,
});

function renderAt(path: string, handlers: Parameters<typeof mockFetch>[0]) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([COURSE]),
    "GET /api/courses/c1/grading-scheme": () => json({ components: [] }),
    "GET /api/courses/c1/materials": () => json([]),
    "GET /api/courses/c1/topics": () => json([]),
    "GET /api/courses/c1/topic-coverage": () =>
      json({ chunk_count: 0, tagged_count: 0, topics: [], untagged: [] }),
    "GET /api/academic-events": () => json([]),
    ...handlers,
  });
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
  return { calls, router };
}

/** The course page with its capture form open. */
async function openCapture(handlers: Parameters<typeof mockFetch>[0] = {}) {
  const rendered = renderAt("/courses/c1", handlers);
  fireEvent.click(
    await screen.findByRole("button", { name: "Capture deadlines" }),
  );
  await screen.findByRole("form", { name: "New capture" });
  return rendered;
}

const fileInput = () =>
  document.querySelector<HTMLInputElement>(
    'form[aria-label="New capture"] input[type="file"]:not([capture])',
  )!;
const upload = (f: File) =>
  fireEvent.change(fileInput(), { target: { files: [f] } });
const submit = () =>
  fireEvent.click(screen.getByRole("button", { name: "Capture" }));

test("rejects a wrong file type", async () => {
  await openCapture();
  upload(new File(["x"], "notes.docx", { type: "application/msword" }));
  expect((await screen.findByRole("alert")).textContent).toContain("JPEG");
});

test("rejects an image over 15 MB", async () => {
  await openCapture();
  const big = new File(["x"], "big.png", { type: "image/png" });
  Object.defineProperty(big, "size", { value: 15 * 1024 * 1024 + 1 });
  upload(big);
  expect((await screen.findByRole("alert")).textContent).toContain("15 MB");
});

test("rejects empty and oversized text", async () => {
  await openCapture();
  submit();
  expect((await screen.findByRole("alert")).textContent).toContain("Paste");
  fireEvent.change(screen.getByLabelText("Or paste text"), {
    target: { value: "a".repeat(50_001) },
  });
  submit();
  await waitFor(() =>
    expect(screen.getByRole("alert").textContent).toContain("50,000"),
  );
});

test("uploads for the course with idempotency and CSRF headers, then opens the review", async () => {
  const append = vi.spyOn(FormData.prototype, "append");
  const { calls, router } = await openCapture({
    "POST /api/captures": () => json({ ...CAPTURE, course_id: "c1" }, 202),
    "GET /api/captures/cap1": () =>
      json({ ...CAPTURE_DETAIL, course_id: "c1" }),
  });
  upload(new File(["png"], "photo.png", { type: "image/png" }));
  submit();
  await waitFor(() =>
    expect(router.state.location.pathname).toBe("/capture/cap1"),
  );
  const post = calls.find((c) => c.method === "POST")!;
  expect(post.headers.get("content-type")).toContain("multipart/form-data");
  expect(post.headers.get("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
  expect(post.headers.get("x-csrf-token")).toBe(ME.csrf_token);
  // jsdom cannot read a multipart body back, so the fields are read as they are appended.
  const fields = Object.fromEntries(append.mock.calls.map(([k, v]) => [k, v]));
  expect(fields.course_id).toBe("c1");
  expect(await screen.findByText("Received")).toBeTruthy();
  // The review leads back to the course it was captured from.
  expect(
    screen.getByRole("link", { name: "SOEN 6431" }).getAttribute("href"),
  ).toBe("/courses/c1");
});

test("shows the server detail on 415 and reuses the key on retry", async () => {
  const { calls } = await openCapture({
    "POST /api/captures": () =>
      json(
        {
          status: 415,
          code: "unsupported_media_type",
          detail: "Not an image.",
        },
        415,
      ),
  });
  fireEvent.change(screen.getByLabelText("Or paste text"), {
    target: { value: "Midterm on Oct 5" },
  });
  submit();
  expect((await screen.findByRole("alert")).textContent).toBe("Not an image.");
  submit();
  await waitFor(() =>
    expect(calls.filter((c) => c.method === "POST")).toHaveLength(2),
  );
  const keys = calls
    .filter((c) => c.method === "POST")
    .map((c) => c.headers.get("idempotency-key"));
  expect(keys[0]).toBe(keys[1]);
});

test("the course page lists its deadlines, what to review, and folds the past away", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-13T15:00:00Z"));
  const { calls } = renderAt("/courses/c1", {
    "GET /api/academic-events": (req) => {
      const status = new URL(req.url).searchParams.get("status");
      return json(
        status === "candidate"
          ? [
              event({
                id: "k1",
                status: "candidate",
                title: "Quiz 3",
                capture_id: "cap1",
              }),
            ]
          : [
              event({
                id: "old",
                title: "Deliverable 1",
                due_at: "2026-10-20T03:59:00Z",
              }),
              event({ id: "ev1", weight_pct: "10.00" }),
            ],
      );
    },
  });
  const section = await screen.findByRole("region", { name: "Deadlines" });
  expect(await within(section).findByText("Deliverable 2")).toBeTruthy();
  expect(within(section).getByText("10%")).toBeTruthy();
  expect(
    within(section)
      .getByRole("link", { name: /1 deadline to review/ })
      .getAttribute("href"),
  ).toBe("/capture/cap1");
  const past = within(section).getByText("Past deadlines (1)");
  expect(past.closest("details")?.open).toBe(false);
  expect(
    calls
      .filter((c) => new URL(c.url).pathname === "/api/academic-events")
      .every((c) => new URL(c.url).searchParams.get("course_id") === "c1"),
  ).toBe(true);
});

test("deleting a deadline asks first, then cancels it", async () => {
  const { calls } = renderAt("/courses/c1", {
    "GET /api/academic-events": (req) =>
      json(
        new URL(req.url).searchParams.get("status") === "confirmed"
          ? [event({ id: "ev1", due_at: "2099-01-01T04:59:00Z" })]
          : [],
      ),
    "DELETE /api/academic-events/ev1": () =>
      new Response(null, { status: 204 }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Delete Deliverable 2" }),
  );
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog.textContent).toContain("Google Calendar");
  expect(calls.some((c) => c.method === "DELETE")).toBe(false);
  fireEvent.click(within(dialog).getByRole("button", { name: "Delete" }));
  await waitFor(() =>
    expect(
      calls
        .filter((c) => c.method === "DELETE")
        .map((c) => new URL(c.url).pathname),
    ).toEqual(["/api/academic-events/ev1"]),
  );
});

test.each([
  ["received", "Received"],
  ["extracting", "Extracting"],
  ["extracted", "Extracted"],
  ["failed", "Failed"],
] as const)("detail renders status %s", async (status, label) => {
  renderAt("/capture/cap1", {
    "GET /api/captures/cap1": () =>
      json({
        ...CAPTURE_DETAIL,
        status,
        error_code: status === "failed" ? "llm_error" : null,
        nothing_found_reason: status === "extracted" ? "No dates found." : null,
      }),
  });
  expect(await screen.findByText(label)).toBeTruthy();
  expect(screen.getByRole("img").getAttribute("src")).toBe(
    "/api/captures/cap1/file",
  );
  if (status === "extracted")
    expect(screen.getByText("No dates found.")).toBeTruthy();
  // The reason code stays on hand, under the plain-words failure.
  if (status === "failed") {
    expect(screen.getByText("Code: llm_error")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Retry" })).toBeTruthy();
  }
});

test("while extracting, progress sits in a live region with the current step", async () => {
  renderAt("/capture/cap1", {
    "GET /api/captures/cap1": () =>
      json({ ...CAPTURE_DETAIL, status: "extracting" }),
  });
  const message = await screen.findByText(
    "Reading your capture. Deadlines show up here in a moment.",
  );
  expect(message.closest("[aria-live=polite]")).toBeTruthy();
  const current = screen.getByText("Reading").closest("li");
  expect(current?.getAttribute("aria-current")).toBe("step");
});

test("on a phone, Take photo opens the camera and Choose file still takes a PDF", async () => {
  await openCapture();
  const camera = screen.getByLabelText("Take photo") as HTMLInputElement;
  expect(camera.getAttribute("capture")).toBe("environment");
  expect(camera.accept).toBe("image/*");
  expect(screen.getByLabelText("Choose file")).toBe(fileInput());
  expect(fileInput().accept).toContain("application/pdf");

  fireEvent.change(camera, {
    target: { files: [new File(["png"], "board.jpg", { type: "image/jpeg" })] },
  });
  expect(await screen.findByText("board.jpg")).toBeTruthy();
  expect(screen.getByLabelText("Choose another file")).toBe(fileInput());
  fireEvent.click(screen.getByRole("button", { name: "Remove file" }));
  expect(screen.queryByText("board.jpg")).toBeNull();
});

test("a screenshot pasted anywhere is picked, but a paste into the text box stays text", async () => {
  await openCapture();
  const shot = new File(["png"], "shot.png", { type: "image/png" });
  fireEvent.paste(screen.getByLabelText("Or paste text"), {
    clipboardData: { files: [shot] },
  });
  expect(screen.queryByText("shot.png")).toBeNull();
  fireEvent.paste(document.body, { clipboardData: { files: [shot] } });
  expect(await screen.findByText("shot.png")).toBeTruthy();
  expect(
    (screen.getByLabelText("Or paste text") as HTMLTextAreaElement).disabled,
  ).toBe(true);
});

test("detail polls every 3 seconds until extracted, with candidates in their timezone", async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  let n = 0;
  const { calls } = renderAt("/capture/cap1", {
    "GET /api/captures/cap1": () => {
      n += 1;
      return n < 2
        ? json({ ...CAPTURE_DETAIL, status: "extracting" })
        : json({
            ...CAPTURE_DETAIL,
            status: "extracted",
            candidates: [
              {
                id: "e1",
                status: "candidate",
                type: "midterm",
                title: "SOEN 6441 midterm",
                course_id: null,
                start_at: "2026-10-05T18:00:00Z",
                end_at: null,
                due_at: null,
                all_day: false,
                timezone: "America/Toronto",
                location: null,
                weight_pct: "25.00",
                source: { kind: "image", capture_id: "cap1" },
                field_confidence: {},
                ambiguity: null,
                possible_duplicate_of: null,
                supersedes_id: null,
              },
            ],
          });
    },
  });
  expect(await screen.findByText("Extracting")).toBeTruthy();
  await vi.advanceTimersByTimeAsync(3100);
  expect(await screen.findByText("Extracted")).toBeTruthy();
  expect(screen.getByText("SOEN 6441 midterm")).toBeTruthy();
  expect(screen.getByDisplayValue("14:00")).toBeTruthy(); // 18:00Z in Toronto
  const count = () =>
    calls.filter((c) => new URL(c.url).pathname === "/api/captures/cap1")
      .length;
  const before = count();
  await vi.advanceTimersByTimeAsync(10_000);
  expect(count()).toBe(before);
});

test("a capture read from a material names it, and the review leads back to its course", async () => {
  renderAt("/capture/cap1", {
    "GET /api/captures/cap1": () =>
      json({
        ...CAPTURE_DETAIL,
        kind: "text",
        status: "extracted",
        course_id: "c1",
        material_id: "m1",
        candidates: [event({ id: "e1", title: "Assignment 4" })],
      }),
    "GET /api/courses/c1/materials": () =>
      json([{ id: "m1", title: "Assignment 4 handout" }]),
  });
  const source = await screen.findByRole("link", {
    name: "Assignment 4 handout",
  });
  expect(source.getAttribute("href")).toBe("/api/materials/m1/file");
  expect(await screen.findByText("All reviewed")).toBeTruthy();
  // The back link and the "show up on the SOEN 6431 page" link.
  expect(
    screen
      .getAllByRole("link", { name: "SOEN 6431" })
      .map((a) => a.getAttribute("href")),
  ).toEqual(["/courses/c1", "/courses/c1"]);
});
