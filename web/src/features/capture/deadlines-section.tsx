import { useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  CameraIcon,
  ChevronDownIcon,
  ChevronRightIcon,
  InboxIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import {
  cancelAcademicEventMutation,
  getMeOptions,
  listAcademicEventsOptions,
} from "@studypilot/api-client/react-query";
import type { AcademicEventOut } from "@studypilot/api-client";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { problemMessage } from "@/lib/api";
import { daysFromToday, formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";
import { ConfirmArchive } from "@/features/courses/confirm-archive";
import { Section } from "@/features/courses/section";
import { TAP } from "@/features/courses/touch";
import { CaptureForm } from "./capture-form";

const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
export const ROW_LINK =
  "-mx-2 flex items-center gap-3 rounded-md px-2 py-3 transition-colors hover:bg-muted/60";

const when = (e: AcademicEventOut) => e.due_at ?? e.start_at;

/** On the course page: capture the course's deadlines, then review, see and delete them. */
export function DeadlinesSection({ courseId }: { courseId: string }) {
  const queryClient = useQueryClient();
  const me = useQuery(getMeOptions());
  const [now] = useState(Date.now);
  const [open, setOpen] = useState(false);
  const confirmed = useQuery(
    listAcademicEventsOptions({
      query: { status: "confirmed", course_id: courseId },
    }),
  );
  const review = useQuery(
    listAcademicEventsOptions({
      query: { status: "candidate", course_id: courseId },
    }),
  );
  const cancel = useMutation({
    ...cancelAcademicEventMutation(),
    onSuccess: () =>
      Promise.all(
        ["listAcademicEvents", "getSemesterOverview"].map((id) =>
          queryClient.invalidateQueries({ queryKey: [{ _id: id }] }),
        ),
      ),
    onError: (e) =>
      toast.error(problemMessage(e, "Could not delete the deadline.")),
  });
  const tz = me.data?.user.timezone ?? "America/Toronto";
  const all = confirmed.data ?? [];
  const past = all.filter((e) => Date.parse(when(e) ?? "") < now).reverse();
  const upcoming = all.filter((e) => !past.includes(e));

  const row = (e: AcademicEventOut) => (
    <EventRow
      key={e.id}
      event={e}
      timezone={tz}
      now={now}
      action={
        <ConfirmArchive
          verb="Delete"
          name={e.title}
          disabled={cancel.isPending}
          onConfirm={() => cancel.mutate({ path: { event_id: e.id } })}
        >
          It is removed here and from your Google Calendar. This cannot be
          undone.
        </ConfirmArchive>
      }
    />
  );

  return (
    <Section
      id="deadlines"
      title="Deadlines"
      description="From a photo, a PDF or pasted text. Only this course's deadlines are kept, and you confirm each one."
      action={
        <Button
          variant={open ? "ghost" : "outline"}
          className={TAP}
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <XIcon /> : <CameraIcon />}
          {open ? "Close" : "Capture deadlines"}
        </Button>
      }
    >
      {open && <CaptureForm courseId={courseId} />}
      {review.data && review.data.length > 0 && (
        <ReviewList items={review.data} />
      )}
      {confirmed.isPending && <LoadingSkeleton label="Loading deadlines" />}
      {confirmed.isError && (
        <InlineError
          title="Could not load deadlines."
          error={confirmed.error}
          onRetry={() => confirmed.refetch()}
        />
      )}
      {confirmed.data &&
        (upcoming.length > 0 ? (
          <ul className="divide-y">{upcoming.map(row)}</ul>
        ) : (
          <p className="text-muted-foreground">No upcoming deadlines.</p>
        ))}
      {past.length > 0 && (
        <details className="group">
          <summary className="flex min-h-10 w-fit cursor-pointer list-none items-center gap-2 rounded-md font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
            Past deadlines ({past.length})
            <ChevronDownIcon className="size-4 text-muted-foreground transition-transform group-open:rotate-180" />
          </summary>
          <ul className="divide-y">{past.map(row)}</ul>
        </details>
      )}
    </Section>
  );
}

/** Candidates read from captures, one row per capture, until each is confirmed or discarded. */
export function ReviewList({ items }: { items: AcademicEventOut[] }) {
  const byCapture = new Map<string | null, AcademicEventOut[]>();
  for (const e of items) {
    byCapture.set(e.capture_id, [...(byCapture.get(e.capture_id) ?? []), e]);
  }
  return (
    <ul className="divide-y">
      {[...byCapture].map(([captureId, group]) => (
        <li key={captureId ?? "none"}>
          <ReviewLink captureId={captureId}>
            <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-amber-500/15 text-amber-700 dark:text-amber-400">
              <InboxIcon aria-hidden="true" className="size-4" />
            </span>
            <span className="grid min-w-0 flex-1 gap-0.5">
              <span className="font-medium">
                {group.length} {group.length === 1 ? "deadline" : "deadlines"}{" "}
                to review
              </span>
              <span className="truncate text-sm text-muted-foreground">
                {preview(group)}
              </span>
            </span>
            <ChevronRightIcon
              aria-hidden="true"
              className="size-4 shrink-0 text-muted-foreground"
            />
          </ReviewLink>
        </li>
      ))}
    </ul>
  );
}

function ReviewLink({
  captureId,
  children,
}: {
  captureId: string | null;
  children: ReactNode;
}) {
  // Every candidate comes from a capture today; a stray one falls back to the course list.
  return captureId ? (
    <Link to="/capture/$id" params={{ id: captureId }} className={ROW_LINK}>
      {children}
    </Link>
  ) : (
    <Link to="/courses" className={ROW_LINK}>
      {children}
    </Link>
  );
}

/** "Midterm, Quiz 1 and 2 more". */
function preview(items: AcademicEventOut[]) {
  const titles = items
    .slice(0, 2)
    .map((e) => e.title)
    .join(", ");
  return items.length > 2 ? `${titles} and ${items.length - 2} more` : titles;
}

export function EventRow({
  event: e,
  code,
  timezone,
  now,
  action,
}: {
  event: AcademicEventOut;
  code?: string;
  timezone: string;
  now: number;
  action?: ReactNode;
}) {
  const at = when(e);
  const days = at === null ? null : daysFromToday(at, timezone, now);
  const time =
    at &&
    (e.all_day
      ? "All day"
      : new Intl.DateTimeFormat("en-CA", {
          timeStyle: "short",
          timeZone: e.timezone,
        }).format(new Date(at)));
  const meta = [code, `${e.type[0].toUpperCase()}${e.type.slice(1)}`, time]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="flex items-center gap-3 py-3">
      {at && <DateChip iso={at} timezone={e.timezone} />}
      <div className="grid min-w-0 flex-1 gap-0.5">
        <p className="truncate font-medium">{e.title}</p>
        <p className="text-sm text-muted-foreground">{meta}</p>
      </div>
      <div className="grid shrink-0 justify-items-end gap-1">
        {days !== null && (
          <span
            className={cn(
              "text-sm first-letter:uppercase",
              days <= 1 && days >= 0 ? "font-medium" : "text-muted-foreground",
            )}
          >
            {RELATIVE.format(days, "day")}
          </span>
        )}
        {e.weight_pct && (
          <Badge variant="secondary">{Number(e.weight_pct)}%</Badge>
        )}
      </div>
      {action}
    </li>
  );
}

/** A calendar-style month and day. Screen readers get the full date instead. */
function DateChip({ iso, timezone }: { iso: string; timezone: string }) {
  const date = new Date(iso);
  const part = (o: Intl.DateTimeFormatOptions) =>
    new Intl.DateTimeFormat("en-CA", { ...o, timeZone: timezone }).format(date);
  return (
    <div className="flex w-12 shrink-0 flex-col items-center rounded-lg border bg-background py-1">
      <span
        aria-hidden="true"
        className="text-[0.625rem] font-medium tracking-wide text-muted-foreground uppercase"
      >
        {part({ month: "short" })}
      </span>
      <span
        aria-hidden="true"
        className="text-lg leading-tight font-semibold tabular-nums"
      >
        {part({ day: "numeric" })}
      </span>
      <span className="sr-only">{formatInZone(iso, timezone, true)}</span>
    </div>
  );
}
