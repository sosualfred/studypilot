import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createCreditMutation,
  getMeOptions,
  getUsageOptions,
} from "@studypilot/api-client/react-query";
import type {
  BudgetUse,
  CreditProvider,
  CreditRunway,
  ModelUse,
} from "@studypilot/api-client";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage } from "@/lib/api";
import { formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";

const PROVIDERS: Record<CreditProvider, string> = {
  anthropic: "Anthropic",
  google: "Google",
};

/** Dollars; amounts under $1 keep four decimals, since one run costs a fraction of a cent. */
const usd = (value: string) => {
  const n = Number(value);
  return `$${n.toFixed(n !== 0 && Math.abs(n) < 1 ? 4 : 2)}`;
};

const AMOUNT = /^\d{1,8}(\.\d{1,2})?$/;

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
          <Models models={usage.data.models} />
          <Credits credits={usage.data.credits} />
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

function Models({ models }: { models: ModelUse[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>By model</CardTitle>
      </CardHeader>
      <CardContent>
        {models.length === 0 ? (
          <p className="text-sm text-muted-foreground">No AI runs yet.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-muted-foreground">
                <th className="py-1 font-normal">Model</th>
                <th className="font-normal">Runs</th>
                <th className="text-right font-normal">Cost</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model} className="border-t">
                  <td className="py-1">{m.model}</td>
                  <td className="tabular-nums">{m.runs}</td>
                  <td className="text-right tabular-nums">{usd(m.cost_usd)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  );
}

function Credits({ credits }: { credits: CreditRunway[] }) {
  const queryClient = useQueryClient();
  const tz = useQuery(getMeOptions()).data?.user.timezone ?? "America/Toronto";
  const save = useMutation(createCreditMutation());
  const [provider, setProvider] = useState<CreditProvider>("anthropic");
  const [amount, setAmount] = useState("");
  const [expires, setExpires] = useState("");
  const [message, setMessage] = useState("");

  const onSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!AMOUNT.test(amount.trim()) || !(Number(amount) > 0)) {
      return setMessage("Enter the balance in dollars, for example 87.50.");
    }
    setMessage("");
    try {
      await save.mutateAsync({
        body: {
          provider,
          starting_usd: amount.trim(),
          as_of: new Date().toISOString(),
          expires_on: expires || null,
        },
      });
      setAmount("");
      setExpires("");
      await queryClient.invalidateQueries({ queryKey: [{ _id: "getUsage" }] });
    } catch (error) {
      setMessage(problemMessage(error, "Could not save the balance."));
    }
  };

  return (
    <Card>
      <CardHeader>
        <CardTitle>Prepaid credit</CardTitle>
        <CardDescription>
          Enter the balance your provider's console shows now. Spend from then
          on is subtracted, and the runway uses the last 30 days of spend.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {credits.map((c) => (
          <div key={c.provider} className="grid gap-0.5 text-sm">
            <p className="font-medium">
              {PROVIDERS[c.provider]}: {usd(c.remaining_usd)} left
            </p>
            <p className="text-muted-foreground">
              {usd(c.starting_usd)} on {formatInZone(c.as_of, tz, true)},{" "}
              {usd(c.spent_usd)} spent since. Last 30 days:{" "}
              {usd(c.burn_30d_usd)}.
            </p>
            <p>
              {c.runway_months === null
                ? "Lasts more than 12 months at this rate."
                : `Lasts about ${c.runway_months} months at this rate.`}
              {c.expires_on &&
                ` Expires ${formatInZone(`${c.expires_on}T12:00:00Z`, "UTC", true)}.`}
            </p>
          </div>
        ))}
        <form
          onSubmit={(e) => void onSave(e)}
          noValidate
          aria-label="Prepaid balance"
          className="flex flex-wrap items-end gap-2"
        >
          <div className="grid gap-1">
            <Label htmlFor="credit-provider">Provider</Label>
            <NativeSelect
              id="credit-provider"
              value={provider}
              onChange={(e) => setProvider(e.target.value as CreditProvider)}
            >
              {Object.entries(PROVIDERS).map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="grid w-32 gap-1">
            <Label htmlFor="credit-amount">Balance (USD)</Label>
            <Input
              id="credit-amount"
              inputMode="decimal"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          </div>
          <div className="grid gap-1">
            <Label htmlFor="credit-expires">Expires (optional)</Label>
            <Input
              id="credit-expires"
              type="date"
              value={expires}
              onChange={(e) => setExpires(e.target.value)}
            />
          </div>
          <Button type="submit" disabled={save.isPending}>
            Save balance
          </Button>
        </form>
        {message && (
          <p role="alert" className="text-sm text-destructive">
            {message}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
