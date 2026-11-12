import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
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
    "Files with macros are not accepted. Save it as .docx or .pptx.",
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

test("kind and status save in place, a failed file retries, and archive deletes", async () => {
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
  await waitFor(() => expect(sent(calls, "DELETE")).toHaveLength(1));
  expect(new URL(sent(calls, "DELETE")[0].url).pathname).toBe(
    "/api/materials/m1",
  );
  expect(sent(calls, "DELETE")[0].headers.get("x-csrf-token")).toBe(
    ME.csrf_token,
  );
});
