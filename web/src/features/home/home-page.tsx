import { useState } from "react";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  BookOpenIcon,
  CalendarCheckIcon,
  CalendarIcon,
  ChevronRightIcon,
} from "lucide-react";
import {
  getMeOptions,
  listAcademicEventsOptions,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import type { CalendarStatus } from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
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
import { DAY } from "@/lib/time";
import {
  EventRow,
  ROW_LINK,
  ReviewList,
} from "@/features/capture/deadlines-section";

export function HomePage() {
  const { data: me } = useSuspenseQuery(getMeOptions());
  const [now] = useState(Date.now);
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Home"
        description="What is due soon, and what still needs your review."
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
        <ReviewList items={q.data} />
      </CardContent>
    </Card>
  );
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
            description="Open a course to capture its deadlines from an outline, a photo or a PDF."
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
