import type { CaptureStatus } from "@studypilot/api-client";

export const STATUS_LABEL: Record<CaptureStatus, string> = {
  received: "Received",
  extracting: "Extracting",
  extracted: "Extracted",
  failed: "Failed",
};

export function formatInZone(iso: string, timeZone: string, dateOnly = false) {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      dateStyle: "medium",
      ...(dateOnly ? {} : { timeStyle: "short" }),
      timeZone,
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}
