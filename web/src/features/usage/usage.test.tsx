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
import type { UsageOut } from "@studypilot/api-client";
import { configureApiClient } from "@/lib/api";
import { createAppRouter } from "@/lib/router";
import { ME, json, mockFetch } from "@/test-utils";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

const USAGE = {
  month: "2026-11",
  total: { feature: "_total", limit_usd: "25.00", spent_usd: "6.412300" },
  features: [
    { feature: "capture", limit_usd: "2.00", spent_usd: "1.710000" },
    { feature: "grading", limit_usd: "3.00", spent_usd: "3.050000" },
    { feature: "tutor", limit_usd: "1.50", spent_usd: "0.000000" },
  ],
  models: [
    { model: "claude-sonnet-5-5", runs: 2, cost_usd: "0.060000" },
    { model: "gemini-flash", runs: 1, cost_usd: "12.500000" },
  ],
  recent_runs: [],
  credits: [
    {
      provider: "anthropic",
      starting_usd: "100.00",
      as_of: "2026-10-03T16:00:00Z",
      expires_on: "2027-10-01",
      spent_usd: "20.000000",
      remaining_usd: "80.000000",
      burn_30d_usd: "10.000000",
      runway_months: "8.0",
    },
    {
      provider: "google",
      starting_usd: "20.00",
      as_of: "2026-11-01T16:00:00Z",
      expires_on: null,
      spent_usd: "0.010000",
      remaining_usd: "19.990000",
      burn_30d_usd: "0.010000",
      runway_months: null,
    },
  ],
} satisfies UsageOut;

const EMPTY = {
  ...USAGE,
  total: { feature: "_total", limit_usd: "25.00", spent_usd: "0" },
  features: [],
  models: [],
  credits: [],
} satisfies UsageOut;

function renderUsage(extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/usage": () => json(USAGE),
    ...extra,
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/usage"] }),
        )}
      />
    </QueryClientProvider>,
  );
  return calls;
}

test("shows spend by model and each provider's runway", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-12T15:00:00Z"));
  renderUsage();
  expect(await screen.findByText("Anthropic: $80.00 left")).toBeTruthy();
  expect(
    screen.getByText("Lasts about 8 months at this rate. Expires Oct 1, 2027."),
  ).toBeTruthy();
  expect(screen.getByText("Google: $19.99 left")).toBeTruthy();
  expect(
    screen.getByText("Lasts more than 12 months at this rate."),
  ).toBeTruthy();
  expect(screen.getByText("$0.0600")).toBeTruthy(); // fractions of a dollar keep 4 decimals
  expect(screen.getByText("$12.50")).toBeTruthy();
  expect(screen.getByText("$6.41")).toBeTruthy(); // the month's total
});

test("a balance is checked, then saved as of now", async () => {
  const calls = renderUsage({
    "POST /api/credits": () => json({ id: "cr1" }, 201),
  });
  const amount = await screen.findByLabelText("Balance (USD)");
  const save = screen.getByRole("button", { name: "Save balance" });
  fireEvent.change(amount, { target: { value: "87.505" } });
  fireEvent.click(save);
  const message = "Enter the balance in dollars, for example 87.50.";
  expect(await screen.findByText(message)).toBeTruthy();
  expect(
    screen.getByRole("textbox", {
      name: "Balance (USD)",
      description: message,
    }),
  ).toBe(amount);
  expect(amount.getAttribute("aria-invalid")).toBe("true");
  expect(document.activeElement).toBe(amount);
  expect(calls.some((c) => c.method === "POST")).toBe(false);

  fireEvent.change(screen.getByLabelText("Provider"), {
    target: { value: "google" },
  });
  fireEvent.change(amount, { target: { value: "87.5" } });
  fireEvent.change(screen.getByLabelText("Expires (optional)"), {
    target: { value: "2027-11-01" },
  });
  fireEvent.click(save);
  await waitFor(() =>
    expect(calls.some((c) => c.method === "POST")).toBe(true),
  );
  const post = calls.find((c) => c.method === "POST")!;
  expect(post.headers.get("x-csrf-token")).toBe(ME.csrf_token);
  const body = (await post.json()) as Record<string, string>;
  expect(body).toMatchObject({
    provider: "google",
    starting_usd: "87.5",
    expires_on: "2027-11-01",
  });
  expect(Date.now() - Date.parse(body.as_of)).toBeLessThan(60_000);
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe(
      "Saved the Google balance.",
    ),
  );
  expect(amount.getAttribute("aria-invalid")).toBeNull();
});

test("a rejected balance shows the server's message", async () => {
  renderUsage({
    "POST /api/credits": () =>
      json(
        {
          status: 422,
          code: "validation_error",
          title: "Validation error",
          detail: "Balance is too large.",
        },
        422,
      ),
  });
  fireEvent.change(await screen.findByLabelText("Balance (USD)"), {
    target: { value: "50" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Save balance" }));
  expect((await screen.findByRole("alert")).textContent).toBe(
    "Balance is too large.",
  );
});

test("budget bars turn amber at 80% and red past the limit, with words", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-30T23:30:00Z"));
  const months: (string | null)[] = [];
  mockFetch({
    "GET /api/me": () => json(ME),
    "GET /api/usage": (req) => {
      months.push(new URL(req.url).searchParams.get("month"));
      return json(USAGE);
    },
  });
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  render(
    <QueryClientProvider client={queryClient}>
      <RouterProvider
        router={createAppRouter(
          queryClient,
          createMemoryHistory({ initialEntries: ["/usage"] }),
        )}
      />
    </QueryClientProvider>,
  );
  const bar = async (name: string) =>
    (await screen.findByRole("progressbar", { name })).firstElementChild!;
  expect((await bar("capture")).className).toContain("bg-amber-500");
  expect((await bar("grading")).className).toContain("bg-destructive");
  expect((await bar("tutor")).className).toContain("bg-primary");
  expect(screen.getByText("$1.71 of $2.00")).toBeTruthy();
  expect(screen.getByText(/Near limit/)).toBeTruthy();
  expect(screen.getByText(/Limit reached/)).toBeTruthy();
  expect(
    screen
      .getByRole("progressbar", { name: "grading" })
      .getAttribute("aria-valuetext"),
  ).toBe("102% used");
  expect(months).toEqual(["2026-11"]); // the UTC month, not Toronto's
});

test("a month with no runs and no balance says so", async () => {
  renderUsage({ "GET /api/usage": () => json(EMPTY) });
  expect(await screen.findByText("No AI runs this month.")).toBeTruthy();
  expect(screen.getByText("No feature budgets are set.")).toBeTruthy();
  expect(
    screen.getByText("No balance yet. Add one below to see how long it lasts."),
  ).toBeTruthy();
});

test("a failed usage page shows the server's message and retries", async () => {
  let down = true;
  renderUsage({
    "GET /api/usage": () =>
      down
        ? json(
            {
              status: 500,
              code: "internal_error",
              title: "Internal server error",
            },
            500,
          )
        : json(EMPTY),
  });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not load usage.");
  expect(alert.textContent).toContain("Internal server error");
  down = false;
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(await screen.findByText("No AI runs this month.")).toBeTruthy();
});
