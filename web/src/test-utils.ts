import type {
  CaptureDetail,
  CaptureOut,
  MeOut,
  SettingsOut,
} from "@studypilot/api-client";
import { vi } from "vitest";

type Handler = (req: Request) => Response | Promise<Response>;

export function json(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

/** Stub global fetch with handlers keyed by "METHOD /path". Returns recorded requests. */
export function mockFetch(handlers: Record<string, Handler>) {
  const calls: Request[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: Request) => {
      calls.push(input.clone());
      const key = `${input.method} ${new URL(input.url).pathname}`;
      const h = handlers[key];
      if (!h) return json({ code: "not_found" }, 404);
      return h(input);
    }),
  );
  return calls;
}

export const ME = {
  user: {
    id: "u1",
    email: "a@example.com",
    display_name: "A",
    timezone: "America/Toronto",
  },
  calendar: {
    status: "not_connected",
    study_calendar_id: null,
    busy_calendar_ids: [],
    last_synced_at: null,
  },
  csrf_token: "tok-123",
  features: { multi_user: false },
} satisfies MeOut;

export const SETTINGS = {
  timezone: "America/Toronto",
  quiet_hours: { start: "22:00", end: "07:00" },
  max_daily_minutes: 240,
  session_minutes: 25,
  reminder_minutes: 15,
  style: { concise: true, avoid_em_dashes: true },
  desired_retention: "0.90",
} satisfies SettingsOut;

export const CAPTURE = {
  id: "cap1",
  status: "received",
  kind: "image",
  course_id: null,
  mime: "image/png",
  size_bytes: 1000,
  page_count: null,
  error_code: null,
  nothing_found_reason: null,
  created_at: "2026-11-12T15:00:00Z",
} satisfies CaptureOut;

export const CAPTURE_DETAIL = {
  ...CAPTURE,
  candidates: [],
} satisfies CaptureDetail;
