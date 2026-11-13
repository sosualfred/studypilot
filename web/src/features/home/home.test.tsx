import {
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider, createMemoryHistory } from "@tanstack/react-router";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import type { AcademicEventOut, CourseOut } from "@studypilot/api-client";
import { configureApiClient } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const event = (over: Partial<AcademicEventOut>): AcademicEventOut => ({
  id: "ev",
  status: "confirmed",
  type: "midterm",
  title: "Midterm exam",
  course_id: null,
  start_at: null,
  end_at: null,
  due_at: null,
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

const course = (over: Partial<CourseOut>): CourseOut => ({
  id: "c",
  code: "SOEN 6441",
  term: "2026-fall",
  title: null,
  credits: null,
  target_letter: null,
  ai_policy: "",
  created_at: "2026-09-01T12:00:00Z",
  ...over,
});

const ACTIVE_ME = { ...ME, calendar: { ...ME.calendar, status: "active" } };

function renderHome({
  me = ME as object,
  confirmed = [] as AcademicEventOut[],
  candidates = [] as AcademicEventOut[],
  courses = [] as CourseOut[],
  upcoming,
}: {
  me?: object;
  confirmed?: AcademicEventOut[];
  candidates?: AcademicEventOut[];
  courses?: CourseOut[];
  upcoming?: () => Response;
} = {}) {
  mockFetch({
    "GET /api/me": () => json(me),
    "GET /api/courses": () => json(courses),
    "GET /api/academic-events": (req) =>
      new URL(req.url).searchParams.get("status") === "candidate"
        ? json(candidates)
        : (upcoming?.() ?? json(confirmed)),
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/"] }),
        )}
      />
    </QueryClientProvider>,
  );
}

test("a new user sees what to do first", async () => {
  renderHome();
  expect(
    await screen.findByText("Nothing due in the next 14 days."),
  ).toBeTruthy();
  expect(await screen.findByText("No courses yet")).toBeTruthy();
  expect(
    screen.getByRole("link", { name: "Add a course" }).getAttribute("href"),
  ).toBe("/courses");
  expect(
    screen
      .getByRole("link", { name: "Connect Google Calendar" })
      .getAttribute("href"),
  ).toBe("/api/calendar/connect");
  expect(screen.queryByRole("link", { name: "Capture deadlines" })).toBeNull();
  expect(screen.queryByRole("heading", { name: "To review" })).toBeNull();
});

test("shows what is due, what to review and the courses", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-12T15:00:00Z")); // Thursday, 10 a.m. in Toronto
  renderHome({
    me: ACTIVE_ME,
    confirmed: [
      event({
        id: "ev1",
        type: "assignment",
        title: "Assignment 2",
        due_at: "2026-11-13T04:59:00Z", // tonight, all day
        all_day: true,
      }),
      event({
        id: "ev2",
        title: "Midterm exam",
        course_id: "c1",
        due_at: "2026-11-17T23:00:00Z",
        weight_pct: "25.00",
      }),
    ],
    candidates: [
      event({
        id: "k1",
        title: "Quiz 1",
        status: "candidate",
        capture_id: "cap1",
      }),
      event({
        id: "k2",
        title: "Quiz 2",
        status: "candidate",
        capture_id: "cap1",
      }),
      event({
        id: "k3",
        title: "Quiz 3",
        status: "candidate",
        capture_id: "cap1",
      }),
      event({
        id: "k4",
        title: "Lab 1",
        status: "candidate",
        capture_id: "cap2",
      }),
    ],
    courses: [
      course({ id: "c1", code: "SOEN 6441", term: "2026-fall" }),
      course({ id: "c2", code: "COMP 6721", term: "2027-winter", title: "AI" }),
    ],
  });

  const midterm = (await screen.findByText("Midterm exam")).closest("li")!;
  expect(
    within(midterm).getByText("SOEN 6441 · Midterm · 6:00 p.m."),
  ).toBeTruthy();
  expect(within(midterm).getByText("in 5 days")).toBeTruthy();
  expect(within(midterm).getByText("25%")).toBeTruthy();
  expect(within(midterm).getByText("Nov 17, 2026")).toBeTruthy(); // for screen readers
  const assignment = screen.getByText("Assignment 2").closest("li")!;
  expect(within(assignment).getByText("Assignment · All day")).toBeTruthy();
  expect(within(assignment).getByText("today")).toBeTruthy();

  expect(screen.queryByText("Google Calendar is not connected")).toBeNull();

  const review = await screen.findByRole("link", {
    name: /3 deadlines to review/,
  });
  expect(review.getAttribute("href")).toBe("/capture/cap1");
  expect(review.textContent).toContain("Quiz 1, Quiz 2 and 1 more");
  expect(
    screen
      .getByRole("link", { name: /1 deadline to review/ })
      .getAttribute("href"),
  ).toBe("/capture/cap2");

  const courses = screen
    .getByRole("heading", { name: "Courses" })
    .closest("[data-slot=card]")!;
  const links = within(courses as HTMLElement).getAllByRole("link");
  expect(links.map((l) => l.getAttribute("href"))).toEqual([
    "/courses",
    "/courses/c2", // the newest term first
    "/courses/c1",
  ]);
  expect(
    within(courses as HTMLElement).getByText("AI · Winter 2027"),
  ).toBeTruthy();
});

test("a failed deadline list shows the server's message and retries", async () => {
  let down = true;
  renderHome({
    upcoming: () =>
      down
        ? json(
            {
              status: 500,
              code: "internal_error",
              title: "Internal server error",
            },
            500,
          )
        : json([]),
  });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not load deadlines.");
  expect(alert.textContent).toContain("Internal server error");
  down = false;
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(
    await screen.findByText("Nothing due in the next 14 days."),
  ).toBeTruthy();
});
