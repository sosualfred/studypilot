import { useRef, useState } from "react";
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
import { FormField } from "@/components/form-field";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { problemMessage } from "@/lib/api";
import { formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";

const PROVIDERS: Record<CreditProvider, string> = {
  anthropic: "Anthropic",
  google: "Google",
};

const money = (digits: number) =>
  new Intl.NumberFormat("en-US", {
    style: "currency",
    currency: "USD",
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
const CENTS = money(2);
const FRACTIONS = money(4);

/** Dollars and cents, like "$1,234.50". */
const dollars = (value: string | number) => CENTS.format(Number(value));

/** Dollars; amounts under $1 keep four decimals, since one run costs a fraction of a cent. */
const usd = (value: string) => {
  const n = Number(value);
  return (n !== 0 && Math.abs(n) < 1 ? FRACTIONS : CENTS).format(n);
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
      <PageHeader
        title="Usage"
        description={`AI spend for ${label}. Budgets reset on the 1st.`}
      />
      {usage.isPending && (
        <Card>
          <CardContent>
            <LoadingSkeleton rows={4} label="Loading usage" />
          </CardContent>
        </Card>
      )}
      {usage.isError && (
        <InlineError
          title="Could not load usage."
          error={usage.error}
          onRetry={() => usage.refetch()}
        />
      )}
      {usage.data && (
        <>
          <ThisMonth total={usage.data.total} />
          <div className="grid items-start gap-6 lg:grid-cols-2">
            <Features features={usage.data.features} />
            <Models models={usage.data.models} />
          </div>
          <Credits credits={usage.data.credits} />
        </>
      )}
    </div>
  );
}

function percent(line: BudgetUse) {
  const limit = Number(line.limit_usd);
  return limit > 0 ? Math.round((Number(line.spent_usd) / limit) * 100) : 0;
}

/** Words for the 80% and 100% thresholds, so the bar's color is not the only cue. */
function threshold(pct: number) {
  if (pct >= 100) return { word: "Limit reached", text: "text-destructive" };
  if (pct >= 80) {
    return { word: "Near limit", text: "text-amber-700 dark:text-amber-400" };
  }
  return null;
}

function ThisMonth({ total }: { total: BudgetUse }) {
  const pct = percent(total);
  const state = threshold(pct);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>This month</h2>
        </CardTitle>
        <CardDescription>
          At 80% a budget moves to faster models. At 100% the features that can
          wait are paused.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        <p className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
          <span className="text-3xl font-semibold tracking-tight tabular-nums">
            {dollars(total.spent_usd)}
          </span>
          <span className="text-sm text-muted-foreground">
            of {dollars(total.limit_usd)} for all features, {pct}% used
          </span>
          {state && (
            <span className={cn("text-sm font-medium", state.text)}>
              {state.word}
            </span>
          )}
        </p>
        <Meter label="All features" pct={pct} />
      </CardContent>
    </Card>
  );
}

function Features({ features }: { features: BudgetUse[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>By feature</h2>
        </CardTitle>
      </CardHeader>
      <CardContent className="grid gap-5">
        {features.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No feature budgets are set.
          </p>
        ) : (
          features.map((f) => (
            <BudgetBar key={f.feature} line={f} label={f.feature} />
          ))
        )}
      </CardContent>
    </Card>
  );
}

function BudgetBar({ line, label }: { line: BudgetUse; label: string }) {
  const pct = percent(line);
  const state = threshold(pct);
  return (
    <div className="grid gap-1.5">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
        <span className="font-medium first-letter:uppercase">
          {label.replaceAll("_", " ")}
        </span>
        <span className="text-muted-foreground tabular-nums">
          <span>
            {dollars(line.spent_usd)} of {dollars(line.limit_usd)}
          </span>
          {state && (
            <span className={cn("font-medium", state.text)}>
              {" "}
              · {state.word}
            </span>
          )}
        </span>
      </div>
      <Meter label={label} pct={pct} />
    </div>
  );
}

function Meter({ label, pct }: { label: string; pct: number }) {
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={100}
      aria-valuenow={Math.min(pct, 100)}
      aria-valuetext={`${pct}% used`}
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
  );
}

function Models({ models }: { models: ModelUse[] }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>By model</h2>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {models.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No AI runs this month.
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Model</TableHead>
                <TableHead className="text-right">Runs</TableHead>
                <TableHead className="text-right">Cost</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {models.map((m) => (
                <TableRow key={m.model}>
                  <TableCell className="whitespace-normal">{m.model}</TableCell>
                  <TableCell className="text-right tabular-nums">
                    {m.runs.toLocaleString("en-CA")}
                  </TableCell>
                  <TableCell className="text-right tabular-nums">
                    {usd(m.cost_usd)}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  );
}

/** How long a balance lasts, in words. `today` is "YYYY-MM-DD". */
function runway(c: CreditRunway, today: string) {
  const expiry = c.expires_on
    ? formatInZone(`${c.expires_on}T12:00:00Z`, "UTC", true)
    : null;
  if (c.expires_on && c.expires_on < today) return `Expired ${expiry}.`;
  const months = c.runway_months === null ? null : Number(c.runway_months);
  const lasts =
    months === null
      ? "Lasts more than 12 months at this rate."
      : months <= 0
        ? "Used up."
        : `Lasts about ${months} ${months === 1 ? "month" : "months"} at this rate.`;
  return expiry ? `${lasts} Expires ${expiry}.` : lasts;
}

function Credits({ credits }: { credits: CreditRunway[] }) {
  const tz = useQuery(getMeOptions()).data?.user.timezone ?? "America/Toronto";
  const today = new Date().toISOString().slice(0, 10);
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Prepaid credit</h2>
        </CardTitle>
        <CardDescription>
          Enter the balance your provider's console shows now. Spend from then
          on is subtracted, and the runway uses the last 30 days of spend.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-6">
        {credits.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            No balance yet. Add one below to see how long it lasts.
          </p>
        ) : (
          <ul className="grid gap-3 sm:grid-cols-2">
            {credits.map((c) => (
              <li
                key={c.provider}
                className="grid content-start gap-1 rounded-lg border p-3 text-sm"
              >
                <p className="text-base font-medium">
                  {PROVIDERS[c.provider]}: {usd(c.remaining_usd)} left
                </p>
                <p className="text-muted-foreground">
                  {usd(c.starting_usd)} on {formatInZone(c.as_of, tz, true)},{" "}
                  {usd(c.spent_usd)} spent since. Last 30 days:{" "}
                  {usd(c.burn_30d_usd)}.
                </p>
                <p>{runway(c, today)}</p>
              </li>
            ))}
          </ul>
        )}
        <CreditForm />
      </CardContent>
    </Card>
  );
}

function CreditForm() {
  const queryClient = useQueryClient();
  const save = useMutation(createCreditMutation());
  const [provider, setProvider] = useState<CreditProvider>("anthropic");
  const [amount, setAmount] = useState("");
  const [expires, setExpires] = useState("");
  const [amountError, setAmountError] = useState<string>();
  const [formError, setFormError] = useState<string>();
  const [status, setStatus] = useState("");
  const amountInput = useRef<HTMLInputElement>(null);

  const onSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setStatus("");
    setFormError(undefined);
    if (!AMOUNT.test(amount.trim()) || !(Number(amount) > 0)) {
      setAmountError("Enter the balance in dollars, for example 87.50.");
      amountInput.current?.focus();
      return;
    }
    setAmountError(undefined);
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
      setStatus(`Saved the ${PROVIDERS[provider]} balance.`);
      await queryClient.invalidateQueries({ queryKey: [{ _id: "getUsage" }] });
    } catch (error) {
      setFormError(problemMessage(error, "Could not save the balance."));
    }
  };

  return (
    <form
      onSubmit={(e) => void onSave(e)}
      noValidate
      aria-labelledby="credit-form-title"
      className="grid gap-4 border-t pt-6"
    >
      <h3 id="credit-form-title" className="font-medium">
        Update a balance
      </h3>
      <div className="grid gap-4 sm:grid-cols-[auto_minmax(0,11rem)_auto]">
        <FormField id="credit-provider" label="Provider">
          {(control) => (
            <NativeSelect
              {...control}
              className="w-full"
              value={provider}
              onChange={(e) => setProvider(e.target.value as CreditProvider)}
            >
              {Object.entries(PROVIDERS).map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          )}
        </FormField>
        <FormField id="credit-amount" label="Balance (USD)" error={amountError}>
          {(control) => (
            <Input
              {...control}
              ref={amountInput}
              inputMode="decimal"
              autoComplete="off"
              placeholder="87.50"
              value={amount}
              onChange={(e) => setAmount(e.target.value)}
            />
          )}
        </FormField>
        <FormField id="credit-expires" label="Expires (optional)">
          {(control) => (
            <Input
              {...control}
              type="date"
              value={expires}
              onChange={(e) => setExpires(e.target.value)}
            />
          )}
        </FormField>
      </div>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button type="submit" disabled={save.isPending}>
          {save.isPending ? "Saving..." : "Save balance"}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {status}
        </p>
      </div>
      {formError && (
        <p role="alert" className="text-sm text-destructive">
          {formError}
        </p>
      )}
    </form>
  );
}
