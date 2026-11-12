import type {
  CandidateOut,
  EventFields,
  EventType,
} from "@studypilot/api-client";
import { toLocal, toUtc } from "@/lib/time";

/** Under this, a confidence badge turns amber (INTEGRATIONS.md section 3). */
export const LOW_CONFIDENCE = 0.8;

export const EVENT_TYPES: EventType[] = [
  "assignment",
  "quiz",
  "midterm",
  "exam",
  "project",
  "lab",
  "presentation",
  "deadline",
  "other",
];

export type CandidateForm = {
  type: EventType;
  title: string;
  course_id: string;
  start_date: string;
  start_time: string;
  end_date: string;
  end_time: string;
  due_date: string;
  due_time: string;
  all_day: boolean;
  location: string;
  weight_pct: string;
};

export type FormErrors = Partial<
  Record<"title" | "start" | "end" | "due" | "weight_pct", string>
>;

const split = (iso: string | null, timeZone: string) =>
  iso ? toLocal(iso, timeZone) : { date: "", time: "" };

/** Form values with times shown in the candidate's own timezone. */
export function toForm(c: CandidateOut): CandidateForm {
  const start = split(c.start_at, c.timezone);
  const end = split(c.end_at, c.timezone);
  const due = split(c.due_at, c.timezone);
  return {
    type: c.type,
    title: c.title,
    course_id: c.course_id ?? "",
    start_date: start.date,
    start_time: start.time,
    end_date: end.date,
    end_time: end.time,
    due_date: due.date,
    due_time: due.time,
    all_day: c.all_day,
    location: c.location ?? "",
    weight_pct: c.weight_pct ?? "",
  };
}

const WEIGHT = /^\d{1,3}(\.\d{1,2})?$/;

/** Validates one candidate and builds its confirm fields, with times in UTC. */
export function parseCandidate(
  f: CandidateForm,
  timeZone: string,
): { fields: EventFields } | { errors: FormErrors } {
  const errors: FormErrors = {};
  const title = f.title.trim();
  if (!title) errors.title = "Add a title.";
  else if (title.length > 200)
    errors.title = "Keep the title under 200 characters.";

  // All-day items start at 00:00 and end or fall due at 23:59 (ALGORITHMS.md section 1).
  const at = (
    key: "start" | "end" | "due",
    date: string,
    time: string,
    allDayTime: string,
  ) => {
    if (!date) return null;
    if (f.all_day) return toUtc(date, allDayTime, timeZone);
    if (time) return toUtc(date, time, timeZone);
    errors[key] = "Add a time, or tick All day.";
    return null;
  };
  const start_at = at("start", f.start_date, f.start_time, "00:00");
  const endDate = f.end_date || (f.end_time ? f.start_date : "");
  const end_at = at("end", endDate, f.end_time, "23:59");
  const due_at = at("due", f.due_date, f.due_time, "23:59");

  if (!f.start_date && !f.due_date)
    errors.due = "Add a due date or a start date.";
  if (f.end_date && !f.start_date) errors.start = "Add the start date too.";
  if (start_at && end_at && end_at <= start_at)
    errors.end = "End must be after start.";

  const weight = f.weight_pct.trim();
  if (weight && !(WEIGHT.test(weight) && Number(weight) <= 100)) {
    errors.weight_pct = "Weight must be from 0 to 100.";
  }

  if (Object.keys(errors).length) return { errors };
  return {
    fields: {
      type: f.type,
      title,
      course_id: f.course_id || null,
      start_at,
      end_at,
      due_at,
      all_day: f.all_day,
      location: f.location.trim() || null,
      weight_pct: weight || null,
    },
  };
}

/** Safe for "Confirm all": every field is confident and nothing needs a decision. */
export function isHighConfidence(c: CandidateOut) {
  const values = Object.values(c.field_confidence);
  return (
    values.length > 0 &&
    values.every((v) => v >= LOW_CONFIDENCE) &&
    !c.ambiguity &&
    !c.possible_duplicate_of &&
    !c.supersedes_id
  );
}
