import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  useForm,
  type UseFormRegister,
  type UseFormSetError,
} from "react-hook-form";
import {
  getMeQueryKey,
  readSettingsOptions,
  readSettingsQueryKey,
  updateSettingsMutation,
} from "@studypilot/api-client/react-query";
import type { SettingsOut } from "@studypilot/api-client";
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
import type { Problem } from "@/lib/api";
import { CalendarSection } from "@/features/calendar/calendar-section";
import type { CalendarResult } from "@/features/calendar/results";
import {
  diffSettings,
  mapServerField,
  settingsResolver,
  toFormValues,
  type FormValues,
  type ParsedValues,
} from "./schema";

const TIMEZONES = Intl.supportedValuesOf("timeZone");

export function SettingsPage({ calendar }: { calendar?: CalendarResult } = {}) {
  const settings = useQuery(readSettingsOptions());
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Settings"
        description="Your calendar, study limits and writing style."
      />
      <Card>
        {/* The calendar section brings its own heading and bottom margin. */}
        <CardContent className="[&>section]:mb-0">
          <CalendarSection result={calendar} />
        </CardContent>
      </Card>
      {settings.isPending && (
        <Card>
          <CardContent>
            <LoadingSkeleton rows={4} label="Loading settings" />
          </CardContent>
        </Card>
      )}
      {settings.isError && (
        <InlineError
          title="Could not load settings."
          error={settings.error}
          onRetry={() => settings.refetch()}
        />
      )}
      {settings.data && <SettingsForm settings={settings.data} />}
    </div>
  );
}

function SettingsForm({ settings }: { settings: SettingsOut }) {
  const queryClient = useQueryClient();
  const mutation = useMutation(updateSettingsMutation());
  const [status, setStatus] = useState("");
  const form = useForm<FormValues, unknown, ParsedValues>({
    resolver: settingsResolver,
    defaultValues: toFormValues(settings),
  });
  const { register, handleSubmit, setError, reset, formState } = form;
  const { errors } = formState;
  const error = (name: keyof FormValues) => errors[name]?.message;

  const onSubmit = async (values: ParsedValues) => {
    setStatus("");
    const patch = diffSettings(settings, values);
    if (Object.keys(patch).length === 0) {
      setStatus("No changes to save.");
      return;
    }
    try {
      const saved = await mutation.mutateAsync({ body: patch });
      queryClient.setQueryData(readSettingsQueryKey(), saved);
      await queryClient.invalidateQueries({ queryKey: readSettingsQueryKey() });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
      reset(toFormValues(saved));
      setStatus("Settings saved.");
    } catch (e) {
      showServerErrors(e as Problem, setError);
    }
  };

  const minutes = (name: keyof FormValues, label: string, hint: string) => (
    <FormField id={name} label={label} hint={hint} error={error(name)}>
      {(control) => (
        <Input {...control} inputMode="numeric" {...register(name)} />
      )}
    </FormField>
  );

  return (
    <form
      onSubmit={handleSubmit(onSubmit)}
      noValidate
      aria-label="Preferences"
      className="grid gap-6"
    >
      <Card>
        <CardHeader>
          <CardTitle className="font-semibold">
            <h2>Study time</h2>
          </CardTitle>
          <CardDescription>
            The planner keeps your study sessions inside these limits.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-6">
          <div className="max-w-sm">
            <FormField id="timezone" label="Timezone" error={error("timezone")}>
              {(control) => (
                <NativeSelect
                  {...control}
                  className="w-full"
                  {...register("timezone")}
                >
                  {(TIMEZONES.includes(settings.timezone)
                    ? TIMEZONES
                    : [settings.timezone, ...TIMEZONES]
                  ).map((tz) => (
                    <NativeSelectOption key={tz} value={tz}>
                      {tz}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              )}
            </FormField>
          </div>
          <fieldset aria-describedby="quiet-hint" className="grid gap-3">
            <legend className="mb-1.5 text-sm font-medium">Quiet hours</legend>
            <p id="quiet-hint" className="text-xs text-muted-foreground">
              No study sessions or reminders between these times.
            </p>
            <div className="grid max-w-sm grid-cols-2 gap-3">
              <FormField
                id="quiet_start"
                label="From"
                error={error("quiet_start")}
              >
                {(control) => (
                  <Input
                    {...control}
                    type="time"
                    {...register("quiet_start")}
                  />
                )}
              </FormField>
              <FormField
                id="quiet_end"
                label="Until"
                error={error("quiet_end")}
              >
                {(control) => (
                  <Input {...control} type="time" {...register("quiet_end")} />
                )}
              </FormField>
            </div>
          </fieldset>
          <div className="grid gap-5 sm:grid-cols-3">
            {minutes(
              "max_daily_minutes",
              "Daily study limit",
              "Minutes, 25 to 720",
            )}
            {minutes("session_minutes", "Session length", "Minutes, 25 to 50")}
            {minutes(
              "reminder_minutes",
              "Reminder lead time",
              "Minutes, 0 to 120",
            )}
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="font-semibold">
            <h2>Flashcards</h2>
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="max-w-sm">
            <FormField
              id="desired_retention"
              label="Desired retention"
              hint="0.70 to 0.97. Higher means more frequent reviews."
              error={error("desired_retention")}
            >
              {(control) => (
                <Input
                  {...control}
                  inputMode="decimal"
                  {...register("desired_retention")}
                />
              )}
            </FormField>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="font-semibold">
            <h2>Writing style</h2>
          </CardTitle>
          <CardDescription>
            How generated answers and notes read.
          </CardDescription>
        </CardHeader>
        <CardContent className="grid gap-3">
          <Checkbox
            name="concise"
            label="Concise answers"
            hint="Short by default. Ask for more detail when you need it."
            register={register}
          />
          <Checkbox
            name="avoid_em_dashes"
            label="Avoid em dashes"
            hint="Generated text uses commas and periods instead."
            register={register}
          />
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Button type="submit" disabled={mutation.isPending}>
          {mutation.isPending ? "Saving..." : "Save"}
        </Button>
        <p role="status" className="text-sm text-muted-foreground">
          {status}
        </p>
      </div>
      {errors.root && (
        <p role="alert" className="text-sm text-destructive">
          {errors.root.message}
        </p>
      )}
    </form>
  );
}

/** A native checkbox in a 40px tall label, with its hint read as the description. */
function Checkbox({
  name,
  label,
  hint,
  register,
}: {
  name: "concise" | "avoid_em_dashes";
  label: string;
  hint: string;
  register: UseFormRegister<FormValues>;
}) {
  return (
    <div className="grid">
      <label className="flex min-h-10 items-center gap-3 text-sm font-medium">
        <input
          id={name}
          type="checkbox"
          aria-describedby={`${name}-hint`}
          className="size-4 shrink-0 accent-primary"
          {...register(name)}
        />
        {label}
      </label>
      <p
        id={`${name}-hint`}
        className="-mt-1.5 pl-7 text-xs text-muted-foreground"
      >
        {hint}
      </p>
    </div>
  );
}

function showServerErrors(
  problem: Problem,
  setError: UseFormSetError<FormValues>,
) {
  let shown = false;
  for (const e of problem.errors ?? []) {
    const name = mapServerField(e.field);
    if (name) {
      // Focus the first one, so a screen reader reads its error.
      setError(name, { message: e.message }, { shouldFocus: !shown });
      shown = true;
    }
  }
  if (!shown) {
    setError("root", {
      message: problem.detail ?? problem.title ?? "Could not save settings.",
    });
  }
}
