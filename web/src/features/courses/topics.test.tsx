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
import type { TopicCoverageOut, TopicOut } from "@studypilot/api-client";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, json, mockFetch } from "@/test-utils";
import { TopicsSection } from "./topics-section";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

const topic = (
  id: string,
  name: string,
  fields: Partial<TopicOut> = {},
): TopicOut => ({
  id,
  course_id: "c1",
  name,
  week: null,
  description: null,
  source: "outline",
  objectives: [],
  ...fields,
});

const TOPICS = [
  topic("t1", "Lambdas", { week: 3, objectives: ["Write a lambda"] }),
  topic("t2", "Streams", { week: 4 }),
];

const COVERAGE: TopicCoverageOut = {
  chunk_count: 11,
  tagged_count: 8,
  topics: [{ topic_id: "t1", chunk_count: 6 }],
  untagged: [
    {
      id: "k1",
      material_id: "m1",
      material_title: "Course outline",
      page_no: 2,
      slide_no: null,
      heading_path: ["Evaluation"],
      preview: "45% Project",
    },
    {
      id: "k2",
      material_id: "m2",
      material_title: "Week 1",
      page_no: null,
      slide_no: 4,
      heading_path: [],
      preview: "Image sources",
    },
    {
      id: "k3",
      material_id: "m1",
      material_title: "Course outline",
      page_no: 1,
      slide_no: null,
      heading_path: ["Contact", "Office hours"],
      preview: "Office hours Thursdays",
    },
  ],
};

function setup(extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/courses/c1/topics": () => json(TOPICS),
    "GET /api/courses/c1/topic-coverage": () => json(COVERAGE),
    ...extra,
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <RouterProvider
        router={createRouter({
          // The topic rows link to the notes doc.
          routeTree: createRootRoute({
            component: () => <TopicsSection courseId="c1" />,
          }),
          history: createMemoryHistory(),
        })}
      />
    </QueryClientProvider>,
  );
  return calls;
}

const sent = (calls: Request[], method: string, path: string) =>
  calls.filter((c) => c.method === method && new URL(c.url).pathname === path);

const SUGGESTED = "Suggested from your materials' headings";

const row = async (name: string) =>
  within((await screen.findByText(name)).closest("li") as HTMLElement);

test("each topic shows its passages or no material yet, and untagged passages link to their page", async () => {
  setup();
  const lambdas = await row("Lambdas");
  expect(await lambdas.findByText("Week 3 · 6 passages")).toBeTruthy();
  expect(lambdas.getByText("Write a lambda")).toBeTruthy();
  expect((await row("Streams")).getByText("No material yet")).toBeTruthy();
  expect(screen.getByText(/Tagged: 8 of 11 passages/)).toBeTruthy();

  expect(screen.getByText("Untagged passages (3)")).toBeTruthy();
  // A heading shows above its preview, unless the preview starts with it.
  expect(screen.getByText("Evaluation")).toBeTruthy();
  expect(screen.getByText("Contact")).toBeTruthy();
  expect(screen.queryByText("Contact › Office hours")).toBeNull();
  const page = screen.getByRole("link", { name: /Course outline, page 2/ });
  expect(page.getAttribute("href")).toBe("/api/materials/m1/file#page=2");
  const slide = screen.getByRole("link", { name: /Week 1, slide 4/ });
  expect(slide.getAttribute("href")).toBe("/api/materials/m2/file");
});

test("adds, edits and deletes a topic, and a taken name shows on its field", async () => {
  let taken = true;
  const calls = setup({
    "POST /api/courses/c1/topics": () =>
      taken
        ? json(
            {
              status: 422,
              title: "Validation failed",
              errors: [{ field: "topics.0.name", message: "already exists" }],
            },
            422,
          )
        : json([topic("t3", "Optional", { source: "manual" })], 201),
    "PATCH /api/topics/t2": () => json(topic("t2", "Java streams")),
    "DELETE /api/topics/t1": () => new Response(null, { status: 204 }),
  });

  fireEvent.click(await screen.findByRole("button", { name: "Add topic" }));
  const form = within(screen.getByRole("form", { name: "New topic" }));
  fireEvent.change(form.getByLabelText("Name"), {
    target: { value: " Optional " },
  });
  fireEvent.change(form.getByLabelText("Week (optional)"), {
    target: { value: "12" },
  });
  fireEvent.change(form.getByLabelText("Learning objectives"), {
    target: { value: "Use Optional\n\n  Avoid null " },
  });
  fireEvent.click(form.getByRole("button", { name: "Save" }));
  expect(await form.findByText("Already exists")).toBeTruthy();
  expect(form.getByLabelText("Name").getAttribute("aria-invalid")).toBe("true");

  taken = false;
  fireEvent.click(form.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Added Optional.")).toBeTruthy();
  const posts = sent(calls, "POST", "/api/courses/c1/topics");
  expect(await posts[1].json()).toEqual({
    topics: [
      {
        name: "Optional",
        week: 12,
        description: null,
        objectives: ["Use Optional", "Avoid null"],
      },
    ],
  });
  expect(posts[1].headers.get("x-csrf-token")).toBe(ME.csrf_token);

  fireEvent.click(screen.getByRole("button", { name: "Edit Streams" }));
  const edit = within(screen.getByRole("form", { name: "Edit Streams" }));
  expect(edit.getByLabelText("Week (optional)")).toHaveProperty("value", "4");
  fireEvent.change(edit.getByLabelText("Name"), {
    target: { value: "Java streams" },
  });
  fireEvent.change(edit.getByLabelText("Week (optional)"), {
    target: { value: "" },
  });
  fireEvent.click(edit.getByRole("button", { name: "Save" }));
  expect(await screen.findByText("Saved Java streams.")).toBeTruthy();
  expect(await sent(calls, "PATCH", "/api/topics/t2")[0].json()).toEqual({
    name: "Java streams",
    week: null,
    description: null,
    objectives: [],
  });

  fireEvent.click(screen.getByRole("button", { name: "Delete Lambdas" }));
  expect(sent(calls, "DELETE", "/api/topics/t1")).toEqual([]);
  fireEvent.click(await screen.findByRole("button", { name: "Delete" }));
  expect(await screen.findByText("Deleted Lambdas.")).toBeTruthy();
  expect(sent(calls, "DELETE", "/api/topics/t1")).toHaveLength(1);
});

test("suggestions are reviewed and the kept ones go in one POST as headings", async () => {
  let indexed = false;
  const calls = setup({
    "POST /api/courses/c1/topics:suggest": () =>
      indexed
        ? json({
            topics: [
              {
                name: "Collectors",
                week: 11,
                description: "Grouping and partitioning",
                objectives: ["Group with groupingBy"],
              },
              {
                name: "Image sources",
                week: null,
                description: null,
                objectives: [],
              },
            ],
          })
        : json(
            { status: 409, title: "Conflict", detail: "No material is ready." },
            409,
          ),
    "POST /api/courses/c1/topics": () =>
      json([topic("t3", "Collectors", { source: "headings" })], 201),
  });

  fireEvent.click(
    await screen.findByRole("button", { name: "Suggest topics" }),
  );
  expect((await screen.findByRole("alert")).textContent).toBe(
    "No material is ready.",
  );

  indexed = true;
  fireEvent.click(screen.getByRole("button", { name: "Suggest topics" }));
  const review = within(await screen.findByRole("group", { name: SUGGESTED }));
  expect(review.getByText("Week 11 · 1 objective")).toBeTruthy();
  fireEvent.click(review.getByLabelText(/Image sources/));
  expect(review.getByText("1 of 2 kept")).toBeTruthy();
  fireEvent.click(review.getByRole("button", { name: "Add 1 topic" }));

  expect(await screen.findByText("Added 1 topic.")).toBeTruthy();
  expect(screen.queryByRole("group", { name: SUGGESTED })).toBeNull();
  const [post] = sent(calls, "POST", "/api/courses/c1/topics");
  expect(await post.json()).toEqual({
    topics: [
      {
        name: "Collectors",
        week: 11,
        description: "Grouping and partitioning",
        objectives: ["Group with groupingBy"],
      },
    ],
    source: "headings",
  });
});

test("a course without material offers no suggestions", async () => {
  setup({
    "GET /api/courses/c1/topics": () => json([]),
    "GET /api/courses/c1/topic-coverage": () =>
      json({ chunk_count: 0, tagged_count: 0, topics: [], untagged: [] }),
  });
  expect(await screen.findByText("No topics yet")).toBeTruthy();
  expect(screen.queryByRole("button", { name: "Suggest topics" })).toBeNull();
  expect(screen.queryByText(/Untagged passages/)).toBeNull();
});
