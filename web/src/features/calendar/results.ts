export type CalendarResult = "connected" | "missing_scopes" | "failed";

export const CALENDAR_RESULTS: readonly CalendarResult[] = [
  "connected",
  "missing_scopes",
  "failed",
];
