import { z } from "zod";
import type { Resolver } from "react-hook-form";
import type { SettingsOut, SettingsPatch } from "@studypilot/api-client";

const int = (label: string, min: number, max: number) =>
  z
    .string()
    .trim()
    .regex(/^\d+$/, `${label} must be a whole number`)
    .transform(Number)
    .pipe(z.number().min(min, `Min ${min}`).max(max, `Max ${max}`));

const time = z.string().regex(/^([01]\d|2[0-3]):[0-5]\d$/, "Use HH:MM");

export const settingsSchema = z.object({
  timezone: z
    .string()
    .min(1, "Pick a timezone")
    .refine(
      (tz) => Intl.supportedValuesOf("timeZone").includes(tz),
      "Unknown timezone",
    ),
  quiet_start: time,
  quiet_end: time,
  max_daily_minutes: int("Daily minutes", 25, 720),
  session_minutes: int("Session minutes", 25, 50),
  reminder_minutes: int("Reminder minutes", 0, 120),
  concise: z.boolean(),
  avoid_em_dashes: z.boolean(),
  desired_retention: z
    .string()
    .trim()
    .regex(/^\d(\.\d+)?$/, "Enter a number like 0.90")
    .transform(Number)
    .pipe(z.number().min(0.7, "Min 0.70").max(0.97, "Max 0.97")),
});

export type FormValues = {
  timezone: string;
  quiet_start: string;
  quiet_end: string;
  max_daily_minutes: string;
  session_minutes: string;
  reminder_minutes: string;
  concise: boolean;
  avoid_em_dashes: boolean;
  desired_retention: string;
};
export type ParsedValues = z.output<typeof settingsSchema>;

/** Small resolver so we need no extra dependency. */
export const settingsResolver: Resolver<
  FormValues,
  unknown,
  ParsedValues
> = async (values) => {
  const result = settingsSchema.safeParse(values);
  if (result.success) return { values: result.data, errors: {} };
  const errors: Record<string, { type: string; message: string }> = {};
  for (const issue of result.error.issues) {
    const key = String(issue.path[0]);
    errors[key] ??= { type: issue.code, message: issue.message };
  }
  return { values: {}, errors };
};

export function toFormValues(s: SettingsOut): FormValues {
  return {
    timezone: s.timezone,
    quiet_start: s.quiet_hours.start ?? "22:00",
    quiet_end: s.quiet_hours.end ?? "07:00",
    max_daily_minutes: String(s.max_daily_minutes),
    session_minutes: String(s.session_minutes),
    reminder_minutes: String(s.reminder_minutes),
    concise: s.style.concise ?? true,
    avoid_em_dashes: s.style.avoid_em_dashes ?? true,
    desired_retention: s.desired_retention,
  };
}

/** Only the fields that differ from the server copy. */
export function diffSettings(
  current: SettingsOut,
  next: ParsedValues,
): SettingsPatch {
  const patch: SettingsPatch = {};
  const cur = toFormValues(current);
  if (next.timezone !== cur.timezone) patch.timezone = next.timezone;
  if (
    next.quiet_start !== cur.quiet_start ||
    next.quiet_end !== cur.quiet_end
  ) {
    patch.quiet_hours = { start: next.quiet_start, end: next.quiet_end };
  }
  if (next.max_daily_minutes !== current.max_daily_minutes) {
    patch.max_daily_minutes = next.max_daily_minutes;
  }
  if (next.session_minutes !== current.session_minutes) {
    patch.session_minutes = next.session_minutes;
  }
  if (next.reminder_minutes !== current.reminder_minutes) {
    patch.reminder_minutes = next.reminder_minutes;
  }
  if (
    next.concise !== cur.concise ||
    next.avoid_em_dashes !== cur.avoid_em_dashes
  ) {
    patch.style = {
      concise: next.concise,
      avoid_em_dashes: next.avoid_em_dashes,
    };
  }
  if (next.desired_retention !== Number(current.desired_retention)) {
    patch.desired_retention = next.desired_retention.toFixed(2);
  }
  return patch;
}

const SERVER_FIELDS: Record<string, keyof FormValues> = {
  timezone: "timezone",
  "quiet_hours.start": "quiet_start",
  "quiet_hours.end": "quiet_end",
  max_daily_minutes: "max_daily_minutes",
  session_minutes: "session_minutes",
  reminder_minutes: "reminder_minutes",
  "style.concise": "concise",
  "style.avoid_em_dashes": "avoid_em_dashes",
  desired_retention: "desired_retention",
};

export function mapServerField(field: string): keyof FormValues | null {
  return SERVER_FIELDS[field.replace(/^body\./, "")] ?? null;
}
