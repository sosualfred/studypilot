import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, beforeAll, expect, test, vi } from "vitest";
import { configureApiClient, setCsrfToken } from "@/lib/api";
import { ME, SETTINGS, json, mockFetch } from "@/test-utils";
import { SettingsPage } from "./settings-page";

beforeAll(configureApiClient);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  setCsrfToken(null);
});

function setup(extra: Parameters<typeof mockFetch>[0] = {}) {
  const calls = mockFetch({
    "GET /api/auth/csrf": () => json({ csrf_token: ME.csrf_token }),
    "GET /api/calendar/status": () => json(ME.calendar),
    "GET /api/settings": () => json(SETTINGS),
    ...extra,
  });
  render(
    <QueryClientProvider
      client={
        new QueryClient({ defaultOptions: { queries: { retry: false } } })
      }
    >
      <SettingsPage />
    </QueryClientProvider>,
  );
  return calls;
}

const patches = (calls: Request[]) => calls.filter((c) => c.method === "PATCH");
const type = (el: HTMLElement, value: string) =>
  fireEvent.change(el, { target: { value } });
const save = () =>
  fireEvent.click(screen.getByRole("button", { name: "Save" }));

test("rejects session minutes 60 and retention 0.5 without calling the API", async () => {
  const calls = setup();
  type(await screen.findByLabelText(/Session length/), "60");
  type(screen.getByLabelText(/Desired retention/), "0.5");
  save();
  expect(await screen.findByText("Max 50")).toBeTruthy();
  expect(screen.getByText("Min 0.70")).toBeTruthy();
  expect(patches(calls)).toHaveLength(0);
});

test("an error is read with its field, and the first one gets focus", async () => {
  setup();
  const session = await screen.findByLabelText(/Session length/);
  type(session, "60");
  save();
  await waitFor(() => expect(document.activeElement).toBe(session));
  expect(session.getAttribute("aria-invalid")).toBe("true");
  expect(
    screen.getByRole("textbox", {
      name: "Session length",
      description: "Minutes, 25 to 50 Max 50",
    }),
  ).toBe(session);
});

test("PATCH sends the CSRF header and only changed fields", async () => {
  const calls = setup({
    "PATCH /api/settings": async (req) =>
      json({ ...SETTINGS, ...(await req.json()) }),
  });
  type(await screen.findByLabelText(/Session length/), "45");
  save();
  await waitFor(() => expect(patches(calls)).toHaveLength(1));
  const patch = patches(calls)[0];
  expect(patch.headers.get("X-CSRF-Token")).toBe("tok-123");
  expect(await patch.json()).toEqual({ session_minutes: 45 });
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe("Settings saved."),
  );
});

test("saving with no changes says so and sends nothing", async () => {
  const calls = setup();
  await screen.findByLabelText(/Session length/);
  save();
  await waitFor(() =>
    expect(screen.getByRole("status").textContent).toBe("No changes to save."),
  );
  expect(patches(calls)).toHaveLength(0);
});

test("shows server 422 errors on the field", async () => {
  setup({
    "PATCH /api/settings": () =>
      json(
        {
          status: 422,
          code: "validation_error",
          errors: [
            { field: "reminder_minutes", message: "Too long for server" },
          ],
        },
        422,
      ),
  });
  const reminder = await screen.findByLabelText(/Reminder lead time/);
  type(reminder, "30");
  save();
  expect(await screen.findByText("Too long for server")).toBeTruthy();
  expect(document.activeElement).toBe(reminder);
});

test("settings that fail to load show the server's message and retry", async () => {
  let down = true;
  setup({
    "GET /api/settings": () =>
      down
        ? json(
            {
              status: 503,
              code: "upstream_unavailable",
              title: "Upstream unavailable",
            },
            503,
          )
        : json(SETTINGS),
  });
  const alert = await screen.findByRole("alert");
  expect(alert.textContent).toContain("Could not load settings.");
  down = false;
  fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
  expect(await screen.findByLabelText(/Session length/)).toBeTruthy();
});
