/*
 * Touch sizes for phones: 40 px controls below the sm breakpoint, the compact shadcn sizes from
 * sm up. Local to the course, materials and capture pages until the shared components pick one.
 */

/** For Button and Input, whose className merges over their own height. */
export const TAP = "h-10 sm:h-8";

/** For icon-only buttons. */
export const TAP_ICON = "size-10 sm:size-8";

/** For NativeSelect, whose className lands on its wrapper, not on the select. */
export const TAP_SELECT = "[&_select]:h-10 sm:[&_select]:h-8";

/** A big tap target: the whole card is the checkbox's label. */
export const CHECK_CARD =
  "flex min-h-10 cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors hover:bg-muted/50 has-checked:border-primary/30 has-checked:bg-muted/50 has-focus-visible:ring-3 has-focus-visible:ring-ring/50";
export const CHECKBOX = "mt-0.5 size-4 shrink-0 accent-primary outline-none";
