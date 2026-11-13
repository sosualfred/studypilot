import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlertIcon,
  CircleCheckIcon,
  CircleDashedIcon,
  type LucideIcon,
} from "lucide-react";
import {
  calendarDisconnectMutation,
  getCalendarStatusOptions,
  getCalendarStatusQueryKey,
  getMeQueryKey,
} from "@studypilot/api-client/react-query";
import type { CalendarStatus } from "@studypilot/api-client";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Alert, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import type { Problem } from "@/lib/api";
import { cn } from "@/lib/utils";

import type { CalendarResult } from "./results";

const RESULT_MESSAGES: Record<CalendarResult, string> = {
  connected: "Calendar connected.",
  missing_scopes: "Allow both calendar permissions to connect.",
  failed: "Could not connect the calendar. Try again.",
};

// Each status has words, so the icon's color is not the only cue.
const STATUS: Record<
  CalendarStatus["status"],
  { label: string; icon: LucideIcon; tone: string }
> = {
  active: {
    label: "Connected",
    icon: CircleCheckIcon,
    tone: "text-emerald-700 dark:text-emerald-400",
  },
  not_connected: {
    label: "Not connected",
    icon: CircleDashedIcon,
    tone: "text-muted-foreground",
  },
  needs_reconnect: {
    label: "Needs reconnecting",
    icon: CircleAlertIcon,
    tone: "text-amber-700 dark:text-amber-400",
  },
  revoked: {
    label: "Disconnected",
    icon: CircleDashedIcon,
    tone: "text-muted-foreground",
  },
};

/** The Calendar card on Settings: status, connect or reconnect, and disconnect. */
export function CalendarSection({ result }: { result?: CalendarResult }) {
  return (
    <Card>
      <CardHeader>
        <CardTitle className="font-semibold">
          <h2>Calendar</h2>
        </CardTitle>
        <CardDescription>
          Confirmed deadlines go to a Study calendar that StudyPilot creates in
          your Google account. Your other calendars are never changed.
        </CardDescription>
      </CardHeader>
      <CardContent className="grid gap-4">
        {result && <ConnectResult result={result} />}
        <Status />
      </CardContent>
    </Card>
  );
}

/** What the OAuth callback reported, from `?calendar=` on the way back. */
function ConnectResult({ result }: { result: CalendarResult }) {
  const ok = result === "connected";
  const Icon = ok ? CircleCheckIcon : CircleAlertIcon;
  return (
    <Alert
      role={ok ? "status" : "alert"}
      variant={ok ? "default" : "destructive"}
    >
      <Icon aria-hidden="true" />
      <AlertTitle>{RESULT_MESSAGES[result]}</AlertTitle>
    </Alert>
  );
}

function Status() {
  const queryClient = useQueryClient();
  const q = useQuery(getCalendarStatusOptions());
  const disconnect = useMutation({
    ...calendarDisconnectMutation(),
    onSettled: async () => {
      await queryClient.invalidateQueries({
        queryKey: getCalendarStatusQueryKey(),
      });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
    },
  });
  if (q.isPending) {
    return <LoadingSkeleton rows={1} label="Loading calendar status" />;
  }
  if (q.isError) {
    return (
      <InlineError
        title="Could not load calendar status."
        error={q.error}
        onRetry={() => q.refetch()}
      />
    );
  }
  const { status, study_calendar_id } = q.data;
  const { label, icon: Icon, tone } = STATUS[status];
  const active = status === "active";
  return (
    <>
      <div className="flex items-start gap-3">
        <Icon aria-hidden="true" className={cn("size-5 shrink-0", tone)} />
        <div className="grid min-w-0 gap-1">
          <p className="font-medium">{label}</p>
          {active && study_calendar_id && (
            // Google calendar IDs are long and unbroken, so they wrap anywhere on a phone.
            <p className="text-muted-foreground wrap-anywhere">
              Study calendar ID: {study_calendar_id}
            </p>
          )}
          {status === "needs_reconnect" && (
            <p className="text-muted-foreground">
              Google stopped accepting StudyPilot's access. Reconnect to keep
              your Study calendar up to date.
            </p>
          )}
        </div>
      </div>
      <div className="flex flex-wrap gap-3">
        {active ? (
          <Button
            variant="outline"
            disabled={disconnect.isPending}
            onClick={() => disconnect.mutate({})}
          >
            {disconnect.isPending ? "Disconnecting..." : "Disconnect"}
          </Button>
        ) : (
          <Button asChild>
            <a href="/api/calendar/connect">
              {status === "not_connected"
                ? "Connect Google Calendar"
                : "Reconnect Google Calendar"}
            </a>
          </Button>
        )}
      </div>
      {disconnect.isError && (
        <p role="alert" className="text-sm text-destructive">
          {(disconnect.error as Problem).code === "upstream_unavailable"
            ? "Google could not be reached. Try again."
            : "Could not disconnect the calendar."}
        </p>
      )}
    </>
  );
}
