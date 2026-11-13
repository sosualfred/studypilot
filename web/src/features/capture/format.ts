import type { CaptureStatus } from "@studypilot/api-client";
import type { CandidateForm } from "./review";

export const STATUS_LABEL: Record<CaptureStatus, string> = {
  received: "Received",
  extracting: "Extracting",
  extracted: "Extracted",
  failed: "Failed",
};

const dayFormat = (withYear: boolean) =>
  new Intl.DateTimeFormat("en-CA", {
    weekday: "short",
    month: "short",
    day: "numeric",
    year: withYear ? "numeric" : undefined,
    timeZone: "UTC",
  });
const TIME = new Intl.DateTimeFormat("en-CA", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
});

/** A wall date "2027-02-20" as "Sat, Feb 20", with the year when it is not this one. */
function day(date: string) {
  const ms = Date.parse(date);
  if (Number.isNaN(ms)) return date;
  const thisYear = date.slice(0, 4) === String(new Date().getFullYear());
  return dayFormat(!thisYear).format(ms);
}

/** A wall time "18:00" on `date` as "6:00 p.m." The form holds wall times, so no zone math. */
function time(date: string, hhmm: string) {
  const ms = Date.parse(`${date}T${hhmm}:00Z`);
  return Number.isNaN(ms) ? hhmm : TIME.format(ms);
}

/** When a candidate happens, in words: "Sat, Feb 20, 6:00 p.m. to 8:00 p.m." or "Due Fri, Mar 6". */
export function whenLabel(f: CandidateForm): string {
  const at = (date: string, hhmm: string) =>
    f.all_day || !hhmm ? day(date) : `${day(date)}, ${time(date, hhmm)}`;
  const parts: string[] = [];
  if (f.start_date) {
    const endDate = f.end_date || (f.end_time ? f.start_date : "");
    let span = at(f.start_date, f.start_time);
    if (endDate && endDate !== f.start_date) {
      span += ` to ${at(endDate, f.end_time)}`;
    } else if (endDate && !f.all_day && f.end_time) {
      span += ` to ${time(endDate, f.end_time)}`;
    }
    parts.push(span);
  }
  if (f.due_date) parts.push(`Due ${at(f.due_date, f.due_time)}`);
  return parts.join(" · ") || "No date yet";
}
