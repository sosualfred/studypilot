import type { Citation } from "@studypilot/api-client";

/** "Week 3, slide 4" or "Outline, page 2". */
export const where = (c: Citation) =>
  [
    c.material_title,
    c.slide_no != null
      ? `slide ${c.slide_no}`
      : c.page_no != null && `page ${c.page_no}`,
  ]
    .filter(Boolean)
    .join(", ");
