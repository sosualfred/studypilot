import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { MaterialOut } from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, json, mockFetch } from "@/test-utils";
import { MaterialsSection } from "./materials-section";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const material = (
  id: string,
  title: string,
  fields: Partial<MaterialOut> = {},
): MaterialOut => ({
  id,
  course_id: "c1",
  kind: "lecture",
  assignment_status: null,
  title,
  mime: "application/pdf",
  size_bytes: 1024 * 1024,
  page_count: 2,
  status: "uploaded",
  error_code: null,
  created_at: "2026-11-12T15:00:00Z",
  ...fields,
});

const LIST = [
  material("m1", "Week 1", { status: "failed", error_code: "parse_failed" }),
  material("m2", "Assignment 1", {
    kind: "assignment",
    assignment_status: "active",
  }),
];

function setup(extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses/c1/materials": () => json(LIST),
    ...extra,
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <MaterialsSection courseId="c1" />
    </QueryClientProvider>,
  );
  return calls;
}

const pick = (file: File) =>
  fireEvent.change(screen.getByLabelText("Material file"), {
    target: { files: [file] },
  });
const upload = () =>
  fireEvent.click(screen.getByRole("button", { name: "Upload" }));
const sent = (calls: Request[], method: string) =>
  calls.filter((c) => c.method === method);

test("lists materials and uploads a file with its kind and title", async () => {
  // jsdom's File never streams through Node's multipart encoder, so the body cannot be read
  // back; record what goes into the form instead.
  const append = vi.spyOn(FormData.prototype, "append");
  const calls = setup({
    "POST /api/courses/c1/materials": () =>
      json(material("m3", "Midterm 2024", { kind: "past_exam" }), 202),
  });
  expect(await screen.findByText("Week 1")).toBeTruthy();
  expect(screen.getAllByText("2 pages, 1.0 MB")).toHaveLength(2);

  pick(new File(["x"], "deck.pptm"));
  upload();
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Files with macros are not accepted. Save it as .docx, .pptx or .xlsx.",
  );
  expect(sent(calls, "POST")).toEqual([]);

  pick(new File(["x"], "deck.pptx"));
  fireEvent.change(screen.getByLabelText("Material kind"), {
    target: { value: "past_exam" },
  });
  fireEvent.change(screen.getByLabelText("Title (optional)"), {
    target: { value: " Midterm 2024 " },
  });
  upload();
  await waitFor(() => expect(sent(calls, "POST")).toHaveLength(1));
  const fields = Object.fromEntries(append.mock.calls.map(([k, v]) => [k, v]));
  expect([fields.kind, fields.title]).toEqual(["past_exam", "Midterm 2024"]);
  expect((fields.file as File).name).toBe("deck.pptx");
  expect(sent(calls, "POST")[0].headers.get("x-csrf-token")).toBe(
    ME.csrf_token,
  );
});

test("kind and status save in place, a failed file retries, and archive asks first", async () => {
  const calls = setup({
    "PATCH /api/materials/m1": () => json(material("m1", "Week 1")),
    "PATCH /api/materials/m2": () => json(LIST[1]),
    "DELETE /api/materials/m1": () => new Response(null, { status: 204 }),
    "POST /api/materials/m1/retry": () =>
      json(material("m1", "Week 1", { status: "uploaded" }), 202),
  });
  fireEvent.change(await screen.findByLabelText("Status of Assignment 1"), {
    target: { value: "submitted" },
  });
  await waitFor(() => expect(sent(calls, "PATCH")).toHaveLength(1));
  expect(await sent(calls, "PATCH")[0].json()).toEqual({
    assignment_status: "submitted",
  });

  fireEvent.change(screen.getByLabelText("Kind of Week 1"), {
    target: { value: "notes" },
  });
  await waitFor(() => expect(sent(calls, "PATCH")).toHaveLength(2));
  expect(await sent(calls, "PATCH")[1].json()).toEqual({ kind: "notes" });
  expect(screen.queryByLabelText("Status of Week 1")).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Retry Week 1" }));
  await waitFor(() => expect(sent(calls, "POST")).toHaveLength(1));
  expect(new URL(sent(calls, "POST")[0].url).pathname).toBe(
    "/api/materials/m1/retry",
  );
  expect(
    screen.queryByRole("button", { name: "Retry Assignment 1" }),
  ).toBeNull();

  fireEvent.click(screen.getByRole("button", { name: "Archive Week 1" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(sent(calls, "DELETE")).toEqual([]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Archive" }));
  await waitFor(() => expect(sent(calls, "DELETE")).toHaveLength(1));
  expect(new URL(sent(calls, "DELETE")[0].url).pathname).toBe(
    "/api/materials/m1",
  );
  expect(sent(calls, "DELETE")[0].headers.get("x-csrf-token")).toBe(
    ME.csrf_token,
  );
});

test("archive opens with Cancel focused, and Cancel keeps the file", async () => {
  const calls = setup({
    "DELETE /api/materials/m1": () => new Response(null, { status: 204 }),
  });
  fireEvent.click(
    await screen.findByRole("button", { name: "Archive Week 1" }),
  );
  const dialog = await screen.findByRole("alertdialog");
  expect(within(dialog).getByText("Archive Week 1?")).toBeTruthy();
  // A second tap or Enter lands on Cancel, not on Archive.
  const cancel = within(dialog).getByRole("button", { name: "Cancel" });
  await waitFor(() => expect(document.activeElement).toBe(cancel));
  fireEvent.click(cancel);
  await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
  expect(sent(calls, "DELETE")).toEqual([]);
  expect(screen.getByText("Week 1")).toBeTruthy();
});

test("a file dropped on the zone is checked, shown and uploaded", async () => {
  const append = vi.spyOn(FormData.prototype, "append");
  const calls = setup({
    "POST /api/courses/c1/materials": () =>
      json(material("m3", "notes.md"), 202),
  });
  await screen.findByText("Week 1");
  const drop = (file: File) =>
    fireEvent.drop(screen.getByLabelText("Material file"), {
      dataTransfer: { files: [file] },
    });

  drop(new File(["x"], "notes.docm"));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Files with macros are not accepted. Save it as .docx, .pptx or .xlsx.",
  );

  drop(new File(["# Notes"], "notes.md"));
  expect(screen.queryByRole("alert")).toBeNull();
  expect(screen.getByText("notes.md, 0.0 MB")).toBeTruthy();
  upload();
  await waitFor(() => expect(sent(calls, "POST")).toHaveLength(1));
  const fields = Object.fromEntries(append.mock.calls.map(([k, v]) => [k, v]));
  expect((fields.file as File).name).toBe("notes.md");
  expect(fields.kind).toBe("lecture");
});

test("each file shows where it is, and a failed one says why", async () => {
  setup({
    "GET /api/courses/c1/materials": () =>
      json([
        material("m1", "Week 1", {
          status: "failed",
          error_code: "parse_failed",
        }),
        material("m2", "Week 2", { status: "ingesting" }),
        material("m3", "Week 3", { status: "indexed" }),
        material("m4", "Week 4", { status: "failed", error_code: "error" }),
        material("m5", "Week 5"),
      ]),
  });
  expect(
    await screen.findByText(
      "Could not read this file. Check that it opens, then retry.",
    ),
  ).toBeTruthy();
  expect(
    screen.getByText(
      "Something went wrong while reading it. Retry, or upload it again.",
    ),
  ).toBeTruthy();
  const badge = { selector: "[data-slot=badge]" };
  for (const label of ["Uploaded", "Reading", "Ready"]) {
    expect(screen.getByText(label, badge)).toBeTruthy();
  }
  expect(screen.getAllByText("Failed", badge)).toHaveLength(2);
  expect(screen.getByText("1 ready, 2 reading, 2 failed")).toBeTruthy();
  expect(
    screen
      .getAllByRole("button", { name: /^Retry/ })
      .map((b) => b.getAttribute("aria-label")),
  ).toEqual(["Retry Week 1", "Retry Week 4"]);
});

test("a pasted link is fetched by the server and uploads like a file", async () => {
  const append = vi.spyOn(FormData.prototype, "append");
  const link =
    "https://d228zi8tz1bntl.cloudfront.net/00/85/0085b5?Signature=s#objectfs-origin=/x.pdf";
  let answer = json(
    { detail: "That link opens a sign-in page.", errors: [] },
    422,
  );
  const calls = setup({
    "POST /api/links:fetch": () => answer,
    "POST /api/courses/c1/materials": () =>
      json(material("m3", "260911 - Course Outline"), 202),
  });
  const field = await screen.findByLabelText("Or paste a link");
  const paste = () =>
    fireEvent.paste(field, { clipboardData: { getData: () => ` ${link} ` } });

  paste();
  expect((await screen.findByRole("alert")).textContent).toBe(
    "That link opens a sign-in page.",
  );
  answer = new Response(new Blob(["%PDF-1.4"]), {
    headers: {
      "content-type": "application/pdf",
      "content-disposition":
        "attachment; filename*=UTF-8''260911%20-%20Course%20Outline.pdf",
    },
  });
  paste();
  expect(
    await screen.findByText("260911 - Course Outline.pdf, 0.0 MB"),
  ).toBeTruthy();
  expect(screen.queryByRole("alert")).toBeNull();
  const fetches = calls.filter((c) => c.url.endsWith("/api/links:fetch"));
  expect(await fetches[1].json()).toEqual({ url: link });

  upload();
  await waitFor(() =>
    expect(sent(calls, "POST").map((c) => new URL(c.url).pathname)).toContain(
      "/api/courses/c1/materials",
    ),
  );
  const file = append.mock.calls.find(([k]) => k === "file")?.[1] as File;
  expect([file.name, file.type]).toEqual([
    "260911 - Course Outline.pdf",
    "application/pdf",
  ]);
});
