import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm, type UseFormSetError } from "react-hook-form";
import {
  getMeQueryKey,
  readSettingsOptions,
  readSettingsQueryKey,
  updateSettingsMutation,
} from "@studypilot/api-client/react-query";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { Problem } from "@/lib/api";
import {
  diffSettings,
  mapServerField,
  settingsResolver,
  toFormValues,
  type FormValues,
  type ParsedValues,
} from "./schema";
import type { SettingsOut } from "@studypilot/api-client";
import { CalendarSection } from "@/features/calendar/calendar-section";
import type { CalendarResult } from "@/features/calendar/results";

const TIMEZONES = Intl.supportedValuesOf("timeZone");

export function SettingsPage({ calendar }: { calendar?: CalendarResult } = {}) {
  const { data, isPending, isError } = useQuery(readSettingsOptions());
  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Settings</h1>
      <CalendarSection result={calendar} />
      {isPending && <p>Loading...</p>}
      {isError && <p role="alert">Could not load settings.</p>}
      {data && <SettingsForm settings={data} />}
    </>
  );
}

function SettingsForm({ settings }: { settings: SettingsOut }) {
  const queryClient = useQueryClient();
  const mutation = useMutation(updateSettingsMutation());
  const form = useForm<FormValues, unknown, ParsedValues>({
    resolver: settingsResolver,
    defaultValues: toFormValues(settings),
  });
  const { register, handleSubmit, setError, reset, formState } = form;
  const { errors } = formState;

  const onSubmit = async (values: ParsedValues) => {
    const patch = diffSettings(settings, values);
    if (Object.keys(patch).length === 0) return;
    try {
      const saved = await mutation.mutateAsync({ body: patch });
      queryClient.setQueryData(readSettingsQueryKey(), saved);
      await queryClient.invalidateQueries({ queryKey: readSettingsQueryKey() });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
      reset(toFormValues(saved));
    } catch (error) {
      showServerErrors(error as Problem, setError);
    }
  };

  const field = (
    name: keyof FormValues,
    label: string,
    input: React.ReactNode,
  ) => (
    <div className="grid gap-1.5">
      <Label htmlFor={name}>{label}</Label>
      {input}
      {errors[name] && (
        <p role="alert" className="text-sm text-destructive">
          {errors[name]?.message}
        </p>
      )}
    </div>
  );
  const num = (name: keyof FormValues, label: string) =>
    field(
      name,
      label,
      <Input id={name} inputMode="numeric" {...register(name)} />,
    );

  return (
    <form
      onSubmit={handleSubmit(onSubmit)}
      noValidate
      className="grid max-w-md gap-4"
    >
      {field(
        "timezone",
        "Timezone",
        <select
          id="timezone"
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm"
          {...register("timezone")}
        >
          {(TIMEZONES.includes(settings.timezone)
            ? TIMEZONES
            : [settings.timezone, ...TIMEZONES]
          ).map((tz) => (
            <option key={tz} value={tz}>
              {tz}
            </option>
          ))}
        </select>,
      )}
      {field(
        "quiet_start",
        "Quiet hours start",
        <Input id="quiet_start" type="time" {...register("quiet_start")} />,
      )}
      {field(
        "quiet_end",
        "Quiet hours end",
        <Input id="quiet_end" type="time" {...register("quiet_end")} />,
      )}
      {num("max_daily_minutes", "Max study minutes per day (25-720)")}
      {num("session_minutes", "Session length in minutes (25-50)")}
      {num("reminder_minutes", "Reminder lead time in minutes (0-120)")}
      {field(
        "desired_retention",
        "Desired retention (0.70-0.97)",
        <Input
          id="desired_retention"
          inputMode="decimal"
          {...register("desired_retention")}
        />,
      )}
      <div className="flex items-center gap-2">
        <input id="concise" type="checkbox" {...register("concise")} />
        <Label htmlFor="concise">Concise answers</Label>
      </div>
      <div className="flex items-center gap-2">
        <input
          id="avoid_em_dashes"
          type="checkbox"
          {...register("avoid_em_dashes")}
        />
        <Label htmlFor="avoid_em_dashes">Avoid em dashes</Label>
      </div>
      {errors.root && (
        <p role="alert" className="text-sm text-destructive">
          {errors.root.message}
        </p>
      )}
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={mutation.isPending}>
          Save
        </Button>
        {mutation.isSuccess && <span role="status">Saved</span>}
      </div>
    </form>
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
      setError(name, { message: e.message });
      shown = true;
    }
  }
  if (!shown) {
    setError("root", {
      message: problem.detail ?? problem.title ?? "Could not save settings.",
    });
  }
}
