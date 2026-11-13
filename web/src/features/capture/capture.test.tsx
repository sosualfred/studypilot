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
import { CAPTURE, CAPTURE_DETAIL, ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

function renderAt(path: string, handlers: Parameters<typeof mockFetch>[0]) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses": () => json([]),
    "GET /api/captures": () => json({ items: [], next_cursor: null }),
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

const fileInput = () =>
  document.querySelector<HTMLInputElement>(
    'input[type="file"]:not([capture])',
  )!;
const upload = (f: File) =>
  fireEvent.change(fileInput(), { target: { files: [f] } });
const submit = () =>
  fireEvent.click(screen.getByRole("button", { name: "Capture" }));

test("rejects a wrong file type", async () => {
  renderAt("/capture", {});
  await screen.findByText("Recent captures");
  upload(new File(["x"], "notes.docx", { type: "application/msword" }));
  expect((await screen.findByRole("alert")).textContent).toContain("JPEG");
});

test("rejects an image over 15 MB", async () => {
  renderAt("/capture", {});
  await screen.findByText("Recent captures");
  const big = new File(["x"], "big.png", { type: "image/png" });
  Object.defineProperty(big, "size", { value: 15 * 1024 * 1024 + 1 });
  upload(big);
  expect((await screen.findByRole("alert")).textContent).toContain("15 MB");
});

test("rejects empty and oversized text", async () => {
  renderAt("/capture", {});
  await screen.findByText("Recent captures");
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

test("uploads multipart with idempotency and CSRF headers, then opens detail", async () => {
  const { calls, router } = renderAt("/capture", {
    "POST /api/captures": () => json(CAPTURE, 202),
    "GET /api/captures/cap1": () => json(CAPTURE_DETAIL),
  });
  await screen.findByText("Recent captures");
  upload(new File(["png"], "photo.png", { type: "image/png" }));
  submit();
  await waitFor(() =>
    expect(router.state.location.pathname).toBe("/capture/cap1"),
  );
  const post = calls.find((c) => c.method === "POST")!;
  expect(post.headers.get("content-type")).toContain("multipart/form-data");
  expect(post.headers.get("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
  expect(post.headers.get("x-csrf-token")).toBe(ME.csrf_token);
  expect(await screen.findByText("Received")).toBeTruthy();
});

test("shows the server detail on 415 and reuses the key on retry", async () => {
  const { calls } = renderAt("/capture", {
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
  await screen.findByText("Recent captures");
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

test("recent captures paginate with Load more", async () => {
  const cursors: (string | null)[] = [];
  renderAt("/capture", {
    "GET /api/captures": (req) => {
      const cursor = new URL(req.url).searchParams.get("cursor");
      cursors.push(cursor);
      return cursor
        ? json({
            items: [{ ...CAPTURE, id: "cap2", kind: "pdf", status: "failed" }],
            next_cursor: null,
          })
        : json({ items: [CAPTURE], next_cursor: "c2" });
    },
  });
  await screen.findByText("Received");
  fireEvent.click(screen.getByRole("button", { name: "Load more" }));
  expect(await screen.findByText("Failed")).toBeTruthy();
  expect(cursors).toEqual([null, "c2"]);
  expect(screen.queryByRole("button", { name: "Load more" })).toBeNull();
  expect(
    screen.getAllByRole("link", { name: /capture|pdf|image/i }).length,
  ).toBeGreaterThan(1);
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
  renderAt("/capture", {});
  await screen.findByText("Recent captures");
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
  renderAt("/capture", {});
  await screen.findByText("Recent captures");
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
