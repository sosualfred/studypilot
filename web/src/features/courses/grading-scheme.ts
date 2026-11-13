import type {
  ComponentDraft,
  ComponentIn,
  ComponentKind,
  ComponentOut,
} from "@studypilot/api-client";

export const KINDS: ComponentKind[] = [
  "assignment",
  "quiz",
  "lab",
  "midterm",
  "final",
  "project",
  "participation",
  "presentation",
  "other",
];

/** One editable row; numbers stay strings until save. */
export type Row = {
  id?: string;
  name: string;
  kind: ComponentKind;
  weight: string;
  items: string;
  drop: string;
  bonus: boolean;
  /** The outline's words for this component, shown under the row. Never sent. */
  source?: { quote: string; page: number | null };
};

export const emptyRow = (): Row => ({
  name: "",
  kind: "assignment",
  weight: "",
  items: "1",
  drop: "0",
  bonus: false,
});

export function toRows(components: ComponentOut[]): Row[] {
  if (components.length === 0) return [emptyRow()];
  return components.map((c) => ({
    id: c.id,
    name: c.name,
    kind: c.kind,
    weight: String(Number(c.weight_pct)),
    items: String(c.item_count),
    drop: String(c.drop_lowest),
    bonus: c.is_bonus,
  }));
}

/** An outline's components as rows. A name the course already has keeps that component's ID,
 * so its recorded results stay. */
export function draftRows(
  drafts: ComponentDraft[],
  existing: ComponentOut[],
): Row[] {
  if (drafts.length === 0) return [emptyRow()];
  const ids = new Map(existing.map((c) => [c.name.toLowerCase(), c.id]));
  return drafts.map((d) => ({
    id: ids.get(d.name.toLowerCase()),
    name: d.name,
    kind: d.kind,
    weight: String(Number(d.weight_pct)),
    items: String(d.item_count ?? 1),
    drop: String(d.drop_lowest ?? 0),
    bonus: d.is_bonus ?? false,
    source: d.source.quote
      ? { quote: d.source.quote, page: d.source.page ?? null }
      : undefined,
  }));
}

/** The non-bonus weights in percent, exactly (hundredths, no float drift). */
export function weightTotal(rows: Row[]): number {
  return (
    rows
      .filter((r) => !r.bonus)
      .reduce((sum, r) => sum + (hundredths(r.weight) ?? 0), 0) / 100
  );
}

const WEIGHT = /^\d{1,3}(\.\d{1,2})?$/;
const COUNT = /^\d{1,3}$/;

/** Weights in hundredths of a percent, so the sum is exact (no float drift). */
export function hundredths(weight: string): number | null {
  return WEIGHT.test(weight.trim()) ? Math.round(Number(weight) * 100) : null;
}

/** No name and no weight: a row that says nothing yet. Never an error, and never saved. */
export const isBlank = (row: Row) => !row.name.trim() && !row.weight.trim();

export function rowError(row: Row): string | null {
  if (isBlank(row)) return null;
  if (!row.name.trim()) return "Name is required.";
  const w = hundredths(row.weight);
  if (w === null || w > 10000) return "Weight is a percent from 0 to 100.";
  if (
    !COUNT.test(row.items) ||
    Number(row.items) < 1 ||
    Number(row.items) > 100
  )
    return "Items is a whole number from 1 to 100.";
  if (!COUNT.test(row.drop) || Number(row.drop) >= Number(row.items))
    return "Drop lowest must be less than the item count.";
  return null;
}

/** "" when the non-bonus weights add up to 100, else what is off. */
export function weightGap(rows: Row[]): string {
  const total = rows
    .filter((r) => !r.bonus)
    .reduce((sum, r) => sum + (hundredths(r.weight) ?? 0), 0);
  if (total === 10000) return "";
  const pct = (h: number) => `${h / 100}%`;
  return total < 10000
    ? `Weights add up to ${pct(total)}, so ${pct(10000 - total)} is missing.`
    : `Weights add up to ${pct(total)}, ${pct(total - 10000)} over.`;
}

export function toBody(rows: Row[]): ComponentIn[] {
  return rows.map((r) => ({
    id: r.id ?? null,
    name: r.name.trim(),
    kind: r.kind,
    weight_pct: r.weight.trim(),
    item_count: Number(r.items),
    drop_lowest: Number(r.drop),
    is_bonus: r.bonus,
  }));
}
