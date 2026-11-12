import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  calendarDisconnectMutation,
  getCalendarStatusOptions,
  getCalendarStatusQueryKey,
  getMeQueryKey,
} from "@studypilot/api-client/react-query";
import { Button } from "@/components/ui/button";
import type { Problem } from "@/lib/api";

import type { CalendarResult } from "./results";

const RESULT_MESSAGES: Record<CalendarResult, string> = {
  connected: "Calendar connected.",
  missing_scopes: "Allow both calendar permissions to connect.",
  failed: "Could not connect the calendar. Try again.",
};

export function CalendarSection({ result }: { result?: CalendarResult }) {
  const queryClient = useQueryClient();
  const { data, isPending, isError } = useQuery(getCalendarStatusOptions());
  const disconnect = useMutation({
    ...calendarDisconnectMutation(),
    onSettled: async () => {
      await queryClient.invalidateQueries({
        queryKey: getCalendarStatusQueryKey(),
      });
      await queryClient.invalidateQueries({ queryKey: getMeQueryKey() });
    },
  });
  const status = data?.status ?? "not_connected";
  const connectLabel =
    status === "needs_reconnect" || status === "revoked"
      ? "Reconnect Google Calendar"
      : "Connect Google Calendar";
  return (
    <section aria-labelledby="calendar-heading" className="mb-8 grid gap-3">
      <h2 id="calendar-heading" className="font-semibold">
        Calendar
      </h2>
      {result && (
        <p
          role={result === "connected" ? "status" : "alert"}
          className={result === "connected" ? "" : "text-sm text-destructive"}
        >
          {RESULT_MESSAGES[result]}
        </p>
      )}
      {isPending && <p>Loading...</p>}
      {isError && <p role="alert">Could not load calendar status.</p>}
      {data && (
        <>
          <p>
            {status === "active" && "Connected"}
            {status === "not_connected" && "Not connected"}
            {status === "needs_reconnect" && "Needs reconnecting"}
            {status === "revoked" && "Disconnected"}
          </p>
          {status === "active" && data.study_calendar_id && (
            <p className="text-sm text-muted-foreground">
              Study calendar ID: {data.study_calendar_id}
            </p>
          )}
          <div className="flex gap-3">
            {status !== "active" && (
              <Button asChild>
                <a href="/api/calendar/connect">{connectLabel}</a>
              </Button>
            )}
            {status === "active" && (
              <Button
                variant="outline"
                disabled={disconnect.isPending}
                onClick={() => disconnect.mutate({})}
              >
                Disconnect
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
      )}
    </section>
  );
}
