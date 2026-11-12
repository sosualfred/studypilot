import { useState } from "react";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CalendarIcon, CameraIcon } from "lucide-react";
import {
  getMeOptions,
  listAcademicEventsOptions,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { DAY, daysFromToday, formatInZone } from "@/lib/time";

const RELATIVE = new Intl.RelativeTimeFormat("en", { numeric: "auto" });

export function HomePage() {
  const { data: me } = useSuspenseQuery(getMeOptions());
  const [now] = useState(Date.now);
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
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Home</h1>
          <p className="text-sm text-muted-foreground">
            What is due in the next 14 days.
          </p>
        </div>
        <Button asChild>
          <Link to="/capture">
            <CameraIcon />
            Capture deadlines
          </Link>
        </Button>
      </div>
      {me.calendar.status !== "active" && (
        <Alert role="note">
          <CalendarIcon />
          <AlertTitle>Google Calendar is not connected</AlertTitle>
          <AlertDescription>
            Connect it in <Link to="/settings">Settings</Link> to see confirmed
            deadlines in your Study calendar.
          </AlertDescription>
        </Alert>
      )}
      <Card>
        <CardHeader>
          <CardTitle>Upcoming</CardTitle>
        </CardHeader>
        <CardContent>
          {events.isPending && <p>Loading...</p>}
          {events.isError && <p role="alert">Could not load deadlines.</p>}
          {events.data?.length === 0 && (
            <p className="text-muted-foreground">
              Nothing due in the next 14 days.
            </p>
          )}
          <ul className="divide-y">
            {events.data?.map((e) => {
              const when = e.due_at ?? e.start_at;
              const days = when
                ? RELATIVE.format(
                    daysFromToday(when, me.user.timezone, now),
                    "day",
                  )
                : "";
              return (
                <li key={e.id} className="flex items-center gap-3 py-2.5">
                  <span className="w-20 shrink-0 text-sm font-medium first-letter:uppercase">
                    {days}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-medium">{e.title}</div>
                    <div className="text-sm text-muted-foreground">
                      {[
                        code(e.course_id),
                        e.type,
                        when && formatInZone(when, e.timezone, e.all_day),
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </div>
                  </div>
                  {e.weight_pct && (
                    <Badge variant="secondary">{Number(e.weight_pct)}%</Badge>
                  )}
                </li>
              );
            })}
          </ul>
        </CardContent>
      </Card>
    </div>
  );
}
