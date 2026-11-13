import { useState, type ReactNode } from "react";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  BookOpenIcon,
  CalendarCheckIcon,
  CalendarIcon,
  CameraIcon,
  ChevronRightIcon,
  InboxIcon,
} from "lucide-react";
import {
  getMeOptions,
  listAcademicEventsOptions,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import type { AcademicEventOut, CalendarStatus } from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { termLabel, termOrder } from "@/lib/term";
import { DAY, daysFromToday, formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";

const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const ROW_LINK =
  "-mx-2 flex items-center gap-3 rounded-md px-2 py-3 transition-colors hover:bg-muted/60";

export function HomePage() {
  const { data: me } = useSuspenseQuery(getMeOptions());
  const [now] = useState(Date.now);
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Home"
        description="What is due soon, and what still needs your review."
        actions={
          <Button asChild>
            <Link to="/capture">
              <CameraIcon aria-hidden="true" />
              Capture deadlines
            </Link>
          </Button>
        }
      />
      <CalendarNote status={me.calendar.status} />
      <ToReview />
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <Upcoming now={now} timezone={me.user.timezone} />
        <Courses />
      </div>
    </div>
  );
}

function CalendarNote({ status }: { status: CalendarStatus["status"] }) {
  if (status === "active") return null;
  const fresh = status === "not_connected";
  return (
    <Alert role="note">
      <CalendarIcon aria-hidden="true" />
      <AlertTitle>
        {fresh
          ? "Google Calendar is not connected"
          : "Google Calendar needs reconnecting"}
      </AlertTitle>
      <AlertDescription>
        {fresh
          ? "Connect it to see confirmed deadlines in your Study calendar."
          : "Reconnect it to keep your Study calendar up to date."}
      </AlertDescription>
      <div className="col-start-2 mt-2">
        {/* The OAuth callback returns to Settings with the result. */}
        <Button asChild variant="outline" size="sm">
          <a href="/api/calendar/connect">
            {fresh ? "Connect Google Calendar" : "Reconnect Google Calendar"}
          </a>
        </Button>
      </div>
    </Alert>
  );
}

/** Candidates read from captures, one row per capture, until each is confirmed or rejected. */
function ToReview() {
  const q = useQuery(
    listAcademicEventsOptions({ query: { status: "candidate" } }),
  );
  if (q.isError) {
    return (
      <InlineError
        title="Could not check for deadlines to review."
        error={q.error}
        onRetry={() => q.refetch()}
      />
    );
  }
  if (!q.data?.length) return null;
  const byCapture = new Map<string | null, AcademicEventOut[]>();
  for (const e of q.data) {
    byCapture.set(e.capture_id, [...(byCapture.get(e.capture_id) ?? []), e]);
  }
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>To review</h2>
        </CardTitle>
        <CardDescription>
          Read from your captures. Nothing reaches your calendar until you
          confirm it.
        </CardDescription>
      </CardHeader>
      <CardContent>
        <ul className="divide-y">
          {[...byCapture].map(([captureId, items]) => (
            <li key={captureId ?? "none"}>
              <ReviewLink captureId={captureId}>
                <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-amber-500/15 text-amber-700 dark:text-amber-400">
                  <InboxIcon aria-hidden="true" className="size-4" />
                </span>
                <span className="grid min-w-0 flex-1 gap-0.5">
                  <span className="font-medium">
                    {items.length}{" "}
                    {items.length === 1 ? "deadline" : "deadlines"} to review
                  </span>
                  <span className="truncate text-sm text-muted-foreground">
                    {preview(items)}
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
      </CardContent>
    </Card>
  );
}

function ReviewLink({
  captureId,
  children,
}: {
  captureId: string | null;
  children: ReactNode;
}) {
  return captureId ? (
    <Link to="/capture/$id" params={{ id: captureId }} className={ROW_LINK}>
      {children}
    </Link>
  ) : (
    <Link to="/capture" className={ROW_LINK}>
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

function Upcoming({ now, timezone }: { now: number; timezone: string }) {
  const events = useQuery(
    listAcademicEventsOptions({
      query: {
        status: "confirmed",
        from: new Date(now).toISOString(),
        to: new Date(now + 14 * DAY).toISOString(),
      },
    }),
  );
  const courses = useQuery(listCoursesOptions());
  const code = (id: string | null) =>
    courses.data?.find((c) => c.id === id)?.code;
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Upcoming</h2>
        </CardTitle>
        <CardDescription>
          Confirmed deadlines for the next 14 days.
        </CardDescription>
        <CardAction>
          <Button asChild variant="ghost" size="sm">
            <Link to="/plan">
              Term plan
              <ChevronRightIcon aria-hidden="true" />
            </Link>
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {events.isPending && <LoadingSkeleton label="Loading deadlines" />}
        {events.isError && (
          <InlineError
            title="Could not load deadlines."
            error={events.error}
            onRetry={() => events.refetch()}
          />
        )}
        {events.data?.length === 0 && (
          <EmptyState
            icon={CalendarCheckIcon}
            title="Nothing due in the next 14 days."
            description="Capture a course outline or a photo of a schedule to add deadlines."
          />
        )}
        {!!events.data?.length && (
          <ul className="divide-y">
            {events.data.map((e) => (
              <EventRow
                key={e.id}
                event={e}
                code={code(e.course_id)}
                timezone={timezone}
                now={now}
              />
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function EventRow({
  event: e,
  code,
  timezone,
  now,
}: {
  event: AcademicEventOut;
  code: string | undefined;
  timezone: string;
  now: number;
}) {
  const when = e.due_at ?? e.start_at;
  const days = when === null ? null : daysFromToday(when, timezone, now);
  const time =
    when &&
    (e.all_day
      ? "All day"
      : new Intl.DateTimeFormat("en-CA", {
          timeStyle: "short",
          timeZone: e.timezone,
        }).format(new Date(when)));
  const meta = [code, `${e.type[0].toUpperCase()}${e.type.slice(1)}`, time]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="flex items-center gap-3 py-3">
      {when && <DateChip iso={when} timezone={e.timezone} />}
      <div className="grid min-w-0 flex-1 gap-0.5">
        <p className="truncate font-medium">{e.title}</p>
        <p className="text-sm text-muted-foreground">{meta}</p>
      </div>
      <div className="grid shrink-0 justify-items-end gap-1">
        {days !== null && (
          <span
            className={cn(
              "text-sm first-letter:uppercase",
              days <= 1 ? "font-medium" : "text-muted-foreground",
            )}
          >
            {RELATIVE.format(days, "day")}
          </span>
        )}
        {e.weight_pct && (
          <Badge variant="secondary">{Number(e.weight_pct)}%</Badge>
        )}
      </div>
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

function Courses() {
  const q = useQuery(listCoursesOptions());
  const courses = [...(q.data ?? [])].sort(
    (a, b) =>
      termOrder(b.term) - termOrder(a.term) || a.code.localeCompare(b.code),
  );
  return (
    <Card>
      <CardHeader>
        <CardTitle>
          <h2>Courses</h2>
        </CardTitle>
        {courses.length > 0 && (
          <CardAction>
            <Button asChild variant="ghost" size="sm">
              <Link to="/courses">
                All courses
                <ChevronRightIcon aria-hidden="true" />
              </Link>
            </Button>
          </CardAction>
        )}
      </CardHeader>
      <CardContent>
        {q.isPending && <LoadingSkeleton label="Loading courses" />}
        {q.isError && (
          <InlineError
            title="Could not load courses."
            error={q.error}
            onRetry={() => q.refetch()}
          />
        )}
        {q.data?.length === 0 && (
          <EmptyState
            icon={BookOpenIcon}
            title="No courses yet"
            description="Add a course to track its grading scheme, results and materials."
            action={
              <Button asChild variant="outline">
                <Link to="/courses">Add a course</Link>
              </Button>
            }
          />
        )}
        {courses.length > 0 && (
          <ul className="divide-y">
            {courses.slice(0, 6).map((c) => (
              <li key={c.id}>
                <Link
                  to="/courses/$id"
                  params={{ id: c.id }}
                  className={ROW_LINK}
                >
                  <span className="grid min-w-0 flex-1 gap-0.5">
                    <span className="font-medium">{c.code}</span>
                    <span className="truncate text-sm text-muted-foreground">
                      {[c.title, termLabel(c.term)].filter(Boolean).join(" · ")}
                    </span>
                  </span>
                  <ChevronRightIcon
                    aria-hidden="true"
                    className="size-4 shrink-0 text-muted-foreground"
                  />
                </Link>
              </li>
            ))}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}
