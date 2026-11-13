import { useState } from "react";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { CalendarRangeIcon, CameraIcon } from "lucide-react";
import {
  getMeOptions,
  getSemesterOverviewOptions,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import type { SemesterOverview } from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { termLabel, termOrder } from "@/lib/term";
import { formatInZone, termOf, toLocal, weekStart } from "@/lib/time";

const dayLabel = (date: string) =>
  formatInZone(`${date}T12:00:00Z`, "UTC", true);

export function PlanPage() {
  const { data: me } = useSuspenseQuery(getMeOptions());
  const [now] = useState(Date.now);
  const today = toLocal(now, me.user.timezone).date;
  const [term, setTerm] = useState(() => termOf(today));
  const courses = useQuery(listCoursesOptions());
  const overview = useQuery(getSemesterOverviewOptions({ query: { term } }));
  const terms = [
    ...new Set([
      termOf(today),
      term,
      ...(courses.data ?? []).map((c) => c.term),
    ]),
  ].sort((a, b) => termOrder(b) - termOrder(a));

  return (
    <div className="grid gap-6">
      <PageHeader
        title="Plan"
        description="Every confirmed deadline this term, by week and course."
        actions={
          <div className="grid gap-1.5">
            <Label htmlFor="term">Term</Label>
            <NativeSelect
              id="term"
              value={term}
              onChange={(e) => setTerm(e.target.value)}
            >
              {terms.map((t) => (
                <NativeSelectOption key={t} value={t}>
                  {termLabel(t)}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
        }
      />
      {overview.isPending && (
        <Card>
          <CardContent>
            <LoadingSkeleton rows={4} label="Loading the plan" />
          </CardContent>
        </Card>
      )}
      {overview.isError && (
        <InlineError
          title="Could not load the plan."
          error={overview.error}
          onRetry={() => overview.refetch()}
        />
      )}
      {overview.data && (
        <Overview
          data={overview.data}
          term={term}
          thisWeek={weekStart(today)}
        />
      )}
    </div>
  );
}

function Overview({
  data,
  term,
  thisWeek,
}: {
  data: SemesterOverview;
  term: string;
  thisWeek: string;
}) {
  if (data.weeks.length === 0) {
    return (
      <EmptyState
        icon={CalendarRangeIcon}
        title={`Nothing confirmed for ${termLabel(term)} yet.`}
        description="Capture an outline or a schedule to fill in the term."
        action={
          <Button asChild>
            <Link to="/capture">
              <CameraIcon aria-hidden="true" />
              Capture deadlines
            </Link>
          </Button>
        }
      />
    );
  }
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>Weight by course</h2>
          </CardTitle>
          <CardDescription>
            The stated weights of this term's confirmed items.
          </CardDescription>
        </CardHeader>
        <CardContent className="flex flex-wrap gap-2">
          {data.courses.map((c) => (
            <Badge key={c.course_id ?? "none"} variant="secondary">
              {c.code ?? "No course"} · {Number(c.weight_pct)}%
            </Badge>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>
            <h2>By week</h2>
          </CardTitle>
          <CardDescription>
            {dayLabel(data.starts_on)} to {dayLabel(data.ends_on)}
          </CardDescription>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead className="w-28 sm:w-52">When</TableHead>
                <TableHead>Item</TableHead>
                <TableHead className="w-16 text-right">Weight</TableHead>
              </TableRow>
            </TableHeader>
            {data.weeks.map((w) => (
              <TableBody key={w.number}>
                <TableRow className="bg-muted/50 hover:bg-muted/50">
                  <TableHead scope="rowgroup" colSpan={3}>
                    Week {w.number} · {dayLabel(w.starts_on)}
                    {w.starts_on === thisWeek && (
                      <Badge className="ml-2">This week</Badge>
                    )}
                  </TableHead>
                </TableRow>
                {w.courses.flatMap((c) =>
                  c.events.map((e) => (
                    <TableRow key={e.id}>
                      <TableCell className="align-top whitespace-normal text-muted-foreground tabular-nums">
                        {formatInZone(e.when, data.timezone, e.all_day)}
                      </TableCell>
                      <TableCell className="align-top whitespace-normal">
                        <span className="block font-medium">{e.title}</span>
                        <span className="block text-muted-foreground">
                          {c.code ?? "No course"} ·{" "}
                          <span className="capitalize">{e.type}</span>
                        </span>
                      </TableCell>
                      <TableCell className="text-right align-top tabular-nums">
                        {e.weight_pct ? (
                          `${Number(e.weight_pct)}%`
                        ) : (
                          <span className="sr-only">None</span>
                        )}
                      </TableCell>
                    </TableRow>
                  )),
                )}
              </TableBody>
            ))}
          </Table>
        </CardContent>
      </Card>
    </>
  );
}
