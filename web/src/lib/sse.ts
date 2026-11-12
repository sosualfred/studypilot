import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { toast } from "sonner";

type DomainEvent = {
  event_id: string;
  type: string;
  aggregate_type: string;
  aggregate_id: string;
  course_id: string | null;
};

/**
 * Event type to the generated query `_id`s it makes stale (API.md section 6, Phase 0 rows).
 * A key like `[{ _id }]` partially matches every query of that operation.
 */
const INVALIDATES: Record<string, string[]> = {
  DeadlineCaptured: ["getCapture", "listCaptures"],
  CaptureFailed: ["getCapture", "listCaptures"],
  DeadlineConfirmed: ["listAcademicEvents", "getSemesterOverview"],
  DeadlineChanged: ["listAcademicEvents", "getSemesterOverview"],
  DeadlineCancelled: ["listAcademicEvents", "getSemesterOverview"],
  CalendarConnected: ["getMe", "getCalendarStatus"],
  CalendarDisconnected: ["getMe", "getCalendarStatus"],
  CourseCreated: ["listCourses"],
  CourseUpdated: ["listCourses"],
  BudgetThresholdReached: ["getUsage"],
  BudgetExhausted: ["getUsage"],
};

/** One EventSource for the signed-in shell: refetch what changed and toast what matters. */
export function useDomainEvents() {
  const queryClient = useQueryClient();
  const router = useRouter();
  useEffect(() => {
    const source = new EventSource("/api/events/stream");
    let dropped = false;
    source.onerror = () => {
      dropped = true;
    };
    source.onopen = () => {
      // Last-Event-ID replays missed events, but out-of-order commits can slip by (EVENTS.md 8).
      if (dropped) void queryClient.invalidateQueries();
      dropped = false;
    };
    source.addEventListener("domain", (message) => {
      const event = JSON.parse(message.data) as DomainEvent;
      for (const id of INVALIDATES[event.type] ?? []) {
        void queryClient.invalidateQueries({ queryKey: [{ _id: id }] });
      }
      const review = `/capture/${event.aggregate_id}`;
      const open = () =>
        void router.navigate({
          to: "/capture/$id",
          params: { id: event.aggregate_id },
        });
      const usage = {
        label: "Usage",
        onClick: () => void router.navigate({ to: "/usage" }),
      };
      const here = router.state.location.pathname === review;
      if (event.type === "DeadlineCaptured" && !here) {
        toast.success("Capture read. Review the deadlines.", {
          action: { label: "Review", onClick: open },
        });
      } else if (event.type === "CaptureFailed" && !here) {
        toast.error("A capture could not be read.", {
          action: { label: "Open", onClick: open },
        });
      } else if (event.type === "BudgetThresholdReached") {
        toast.warning(
          "80% of an AI budget is used. Some features now use faster models.",
          {
            action: usage,
          },
        );
      } else if (event.type === "BudgetExhausted") {
        toast.error(
          "An AI budget is used up for this month. Some features are paused.",
          {
            action: usage,
          },
        );
      }
    });
    return () => source.close();
  }, [queryClient, router]);
}
