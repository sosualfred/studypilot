import type { ComponentKind } from "@studypilot/api-client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { KINDS, rowError, type Row } from "./grading-scheme";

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
          <fieldset key={i} className="rounded-lg border p-3">
            <legend className="sr-only">Component {n}</legend>
            <div className="flex flex-wrap items-end gap-2">
              <div className="grid gap-1">
                <Label htmlFor={`name-${i}`}>Name</Label>
                <Input
                  id={`name-${i}`}
                  value={row.name}
                  onChange={(e) => update(i, { name: e.target.value })}
                />
              </div>
              <div className="grid gap-1">
                <Label htmlFor={`kind-${i}`}>Kind</Label>
                <NativeSelect
                  id={`kind-${i}`}
                  value={row.kind}
                  onChange={(e) =>
                    update(i, { kind: e.target.value as ComponentKind })
                  }
                >
                  {KINDS.map((k) => (
                    <NativeSelectOption key={k} value={k}>
                      {k}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
              <div className="grid w-24 gap-1">
                <Label htmlFor={`weight-${i}`}>Weight %</Label>
                <Input
                  id={`weight-${i}`}
                  inputMode="decimal"
                  value={row.weight}
                  onChange={(e) => update(i, { weight: e.target.value })}
                />
              </div>
              <div className="grid w-20 gap-1">
                <Label htmlFor={`items-${i}`}>Items</Label>
                <Input
                  id={`items-${i}`}
                  inputMode="numeric"
                  value={row.items}
                  onChange={(e) => update(i, { items: e.target.value })}
                />
              </div>
              <div className="grid w-24 gap-1">
                <Label htmlFor={`drop-${i}`}>Drop lowest</Label>
                <Input
                  id={`drop-${i}`}
                  inputMode="numeric"
                  value={row.drop}
                  onChange={(e) => update(i, { drop: e.target.value })}
                />
              </div>
              <label className="flex items-center gap-2 pb-2 text-sm">
                <input
                  type="checkbox"
                  checked={row.bonus}
                  onChange={(e) => update(i, { bonus: e.target.checked })}
                />
                Bonus
              </label>
              <Button
                variant="outline"
                size="sm"
                aria-label={`Remove component ${n}`}
                onClick={() => setRows(rows.filter((_, j) => j !== i))}
              >
                Remove
              </Button>
            </div>
            {error && <p className="mt-2 text-sm text-destructive">{error}</p>}
          </fieldset>
        );
      })}
    </div>
  );
}
