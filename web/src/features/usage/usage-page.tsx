import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { getUsageOptions } from "@studypilot/api-client/react-query";
import type { BudgetUse } from "@studypilot/api-client";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { cn } from "@/lib/utils";

/** Budgets are kept per UTC month (DATA_MODEL `budgets.month`). */
const thisMonth = () => new Date().toISOString().slice(0, 7);

export function UsagePage() {
  const [month] = useState(thisMonth);
  const usage = useQuery(getUsageOptions({ query: { month } }));
  const label = new Intl.DateTimeFormat("en-CA", {
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  }).format(Date.parse(`${month}-01`));
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Usage</h1>
        <p className="text-sm text-muted-foreground">
          AI spend for {label}. Budgets reset on the 1st.
        </p>
      </div>
      {usage.isPending && <p>Loading...</p>}
      {usage.isError && <p role="alert">Could not load usage.</p>}
      {usage.data && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>This month</CardTitle>
              <CardDescription>
                At 80% a budget moves to faster models. At 100% the features
                that can wait are paused.
              </CardDescription>
            </CardHeader>
            <CardContent>
              <BudgetBar line={usage.data.total} label="All features" />
            </CardContent>
          </Card>
          <Card>
            <CardHeader>
              <CardTitle>By feature</CardTitle>
            </CardHeader>
            <CardContent className="grid gap-4">
              {usage.data.features.map((f) => (
                <BudgetBar key={f.feature} line={f} label={f.feature} />
              ))}
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}

function BudgetBar({ line, label }: { line: BudgetUse; label: string }) {
  const spent = Number(line.spent_usd);
  const limit = Number(line.limit_usd);
  const pct = limit > 0 ? Math.round((spent / limit) * 100) : 0;
  return (
    <div className="grid gap-1.5">
      <div className="flex justify-between gap-2 text-sm">
        <span className="first-letter:uppercase">{label}</span>
        <span className="text-muted-foreground tabular-nums">
          ${spent.toFixed(2)} of ${limit.toFixed(2)}
        </span>
      </div>
      <div
        role="progressbar"
        aria-label={label}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.min(pct, 100)}
        className="h-2 overflow-hidden rounded-full bg-muted"
      >
        <div
          className={cn(
            "h-full rounded-full",
            pct >= 100
              ? "bg-destructive"
              : pct >= 80
                ? "bg-amber-500"
                : "bg-primary",
          )}
          style={{ width: `${Math.min(pct, 100)}%` }}
        />
      </div>
    </div>
  );
}
