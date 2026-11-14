import { useEffect } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "@tanstack/react-router";
import { toast } from "sonner";
import { getCaptureOptions } from "@studypilot/api-client/react-query";

type DomainEvent = {
  event_id: string;
  type: string;
  aggregate_type: string;
  aggregate_id: string;
  course_id: string | null;
};

/**
 * Event type to the generated query `_id`s it makes stale (API.md section 6).
 * A key like `[{ _id }]` partially matches every query of that operation.
 */
const INVALIDATES: Record<string, string[]> = {
  DeadlineCaptured: ["getCapture", "listCaptures", "listAcademicEvents"],
  CaptureFailed: ["getCapture", "listCaptures"],
  DeadlineConfirmed: ["listAcademicEvents", "getSemesterOverview"],
  DeadlineChanged: ["listAcademicEvents", "getSemesterOverview"],
  DeadlineCancelled: ["listAcademicEvents", "getSemesterOverview"],
  CalendarConnected: ["getMe", "getCalendarStatus"],
  CalendarDisconnected: ["getMe", "getCalendarStatus"],
  CourseCreated: ["listCourses"],
  CourseUpdated: ["listCourses"],
  GradingSchemeSet: ["getGradingScheme", "getProjection"],
  ResultRecorded: ["listResults", "getProjection"],
  ResultDeleted: ["listResults", "getProjection"],
  OutlineExtracted: ["getOutline"],
  OutlineFailed: ["getOutline"],
  MaterialUploaded: ["listMaterials"],
  AssignmentSubmitted: ["listMaterials"],
  MaterialIndexed: ["listMaterials", "getTopicCoverage"],
  MaterialFailed: ["listMaterials"],
  TopicsUpdated: ["listTopics", "getTopicCoverage"],
  ChunksTagged: ["getTopicCoverage"],
  NotesGenerated: ["getTopicNotes"],
  NotesFailed: ["getTopicNotes"],
  CardsCreated: ["getTopicCards", "getDueCards"],
  CardsFailed: ["getTopicCards"],
  CardReviewed: ["getDueCards", "getTopicCards"],
  BudgetThresholdReached: ["getUsage"],
  BudgetExhausted: ["getUsage"],
};

/** One EventSource for the signed-in shell: refetch what changed and toast what matters. */
export function useDomainEvents() {
  const queryClient = useQueryClient();
  const router = useRouter();
  useEffect(() => {
    const onDomain = (message: MessageEvent<string>) => {
      const event = JSON.parse(message.data) as DomainEvent;
      for (const id of INVALIDATES[event.type] ?? []) {
        void queryClient.invalidateQueries({ queryKey: [{ _id: id }] });
      }
      const open = () =>
        void router.navigate({
          to: "/capture/$id",
          params: { id: event.aggregate_id },
        });
      const openOutline = () =>
        void router.navigate({
          to: "/outlines/$id",
          params: { id: event.aggregate_id },
        });
      const usage = {
        label: "Usage",
        onClick: () => void router.navigate({ to: "/usage" }),
      };
      const here = [
        `/capture/${event.aggregate_id}`,
        `/outlines/${event.aggregate_id}`,
      ].includes(router.state.location.pathname);
      if (event.type === "DeadlineCaptured" && !here) {
        // Materials are captured on their own (M-21), so a read that found nothing stays quiet.
        void queryClient
          .fetchQuery(
            getCaptureOptions({ path: { capture_id: event.aggregate_id } }),
          )
          .then(({ candidates }) => {
            const n = candidates.filter((c) => c.status === "candidate").length;
            if (n === 0) return;
            toast.success(
              `${n} new ${n === 1 ? "deadline" : "deadlines"} to review.`,
              { action: { label: "Review", onClick: open } },
            );
          })
          .catch(() => {}); // the course page and Home still list them
      } else if (event.type === "CaptureFailed" && !here) {
        toast.error("A capture could not be read.", {
          action: { label: "Open", onClick: open },
        });
      } else if (event.type === "OutlineExtracted" && !here) {
        toast.success("Outline read. Review it before it is saved.", {
          action: { label: "Review", onClick: openOutline },
        });
      } else if (event.type === "OutlineFailed" && !here) {
        toast.error("An outline could not be read.", {
          action: { label: "Open", onClick: openOutline },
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
    };
    let source: EventSource;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let dropped = false;
    const connect = () => {
      source = new EventSource("/api/events/stream");
      source.onerror = () => {
        dropped = true;
        // A non-200 reply on reconnect (a 502 mid-deploy) closes an EventSource for good.
        // ponytail: fixed 10 s retry, also while signed out (EventSource hides the status);
        // add backoff if a long outage makes it noisy.
        if (source.readyState === EventSource.CLOSED) {
          retry = setTimeout(connect, 10_000);
        }
      };
      source.onopen = () => {
        // Last-Event-ID replays missed events, but out-of-order commits can slip by (EVENTS.md 8),
        // and a new EventSource after a retry sends no Last-Event-ID at all.
        if (dropped) void queryClient.invalidateQueries();
        dropped = false;
      };
      source.addEventListener("domain", onDomain);
    };
    connect();
    return () => {
      clearTimeout(retry);
      source.close();
    };
  }, [queryClient, router]);
}
