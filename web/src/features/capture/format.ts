import type { CaptureStatus } from "@studypilot/api-client";

export const STATUS_LABEL: Record<CaptureStatus, string> = {
  received: "Received",
  extracting: "Extracting",
  extracted: "Extracted",
  failed: "Failed",
};
