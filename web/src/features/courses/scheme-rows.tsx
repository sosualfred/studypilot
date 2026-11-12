import type { ReactNode } from "react";
import type { ComponentKind } from "@studypilot/api-client";
import { QuoteIcon, Trash2Icon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { cn } from "@/lib/utils";
import {
  KINDS,
  rowError,
  weightGap,
  weightTotal,
  type Row,
} from "./grading-scheme";
import { TAP, TAP_SELECT } from "./touch";

function Field({
  id,
  label,
  className,
  children,
}: {
  id: string;
  label: string;
  className?: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("grid content-start gap-1.5", className)}>
      <Label htmlFor={id}>{label}</Label>
      {children}
    </div>
  );
}

/** The editable component rows of a grading scheme: the course page and the outline review. */
export function SchemeRows({
  rows,
  setRows,
  serverErrors,
}: {
  rows: Row[];
  setRows: (rows: Row[]) => void;
  serverErrors: Record<string, string>;
}) {
  const update = (i: number, change: Partial<Row>) =>
    setRows(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));
  return (
    <div className="grid gap-3">
      {rows.map((row, i) => {
        const error =
          rowError(row) ??
          Object.entries(serverErrors).find(([f]) =>
            f.startsWith(`components.${i}.`),
          )?.[1];
        const n = i + 1;
        return (
          <fieldset
            key={i}
            className={cn(
              "grid gap-3 rounded-lg border p-3",
              error && "border-destructive/50",
            )}
          >
            <legend className="sr-only">Component {n}</legend>
            {/* Two columns on a phone, four from sm up. */}
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
              <Field id={`name-${i}`} label="Name" className="col-span-2">
                <Input
                  id={`name-${i}`}
                  className={TAP}
                  value={row.name}
                  onChange={(e) => update(i, { name: e.target.value })}
                />
              </Field>
              <Field id={`kind-${i}`} label="Kind">
                <NativeSelect
                  id={`kind-${i}`}
                  className={cn("w-full", TAP_SELECT)}
                  value={row.kind}
                  onChange={(e) =>
                    update(i, { kind: e.target.value as ComponentKind })
                  }
                >
                  {KINDS.map((k) => (
                    <NativeSelectOption key={k} value={k}>
                      {k[0].toUpperCase() + k.slice(1)}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </Field>
              <Field id={`weight-${i}`} label="Weight %">
                <Input
                  id={`weight-${i}`}
                  inputMode="decimal"
                  className={TAP}
                  value={row.weight}
                  onChange={(e) => update(i, { weight: e.target.value })}
                />
              </Field>
              <Field id={`items-${i}`} label="Items">
                <Input
                  id={`items-${i}`}
                  inputMode="numeric"
                  className={TAP}
                  value={row.items}
                  onChange={(e) => update(i, { items: e.target.value })}
                />
              </Field>
              <Field id={`drop-${i}`} label="Drop lowest">
                <Input
                  id={`drop-${i}`}
                  inputMode="numeric"
                  className={TAP}
                  value={row.drop}
                  onChange={(e) => update(i, { drop: e.target.value })}
                />
              </Field>
              <label className="flex min-h-10 items-center gap-2 self-end sm:min-h-8">
                <input
                  type="checkbox"
                  className="size-4 accent-primary"
                  checked={row.bonus}
                  onChange={(e) => update(i, { bonus: e.target.checked })}
                />
                Bonus
              </label>
              <Button
                variant="ghost"
                className={cn(
                  TAP,
                  "self-end justify-self-end text-muted-foreground",
                )}
                aria-label={`Remove component ${n}`}
                onClick={() => setRows(rows.filter((_, j) => j !== i))}
              >
                <Trash2Icon />
                Remove
              </Button>
            </div>
            {row.source && (
              <p className="flex gap-2 text-xs text-muted-foreground">
                <QuoteIcon className="mt-px size-3.5 shrink-0" />
                <span>
                  <span className="sr-only">The outline says </span>"
                  {row.source.quote}"
                  {row.source.page !== null && ` (page ${row.source.page})`}
                </span>
              </p>
            )}
            {error && <p className="text-sm text-destructive">{error}</p>}
          </fieldset>
        );
      })}
    </div>
  );
}

/** The weight total under the rows: the gap in words and a bar, so a miss shows at a glance. */
export function WeightTotal({ rows }: { rows: Row[] }) {
  const gap = weightGap(rows);
  const total = weightTotal(rows);
  return (
    <div className="grid gap-1.5">
      <p
        className={cn(
          "font-medium",
          gap ? "text-destructive" : "text-emerald-700 dark:text-emerald-400",
        )}
      >
        {gap || "Weights add up to 100%."}
      </p>
      <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-muted">
        <div
          className={cn(
            "h-full rounded-full",
            total > 100
              ? "bg-destructive"
              : total === 100
                ? "bg-emerald-600 dark:bg-emerald-400"
                : "bg-primary",
          )}
          style={{ width: `${Math.min(total, 100)}%` }}
        />
      </div>
    </div>
  );
}
