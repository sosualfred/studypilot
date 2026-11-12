import { Fragment, useState } from "react";
import { useQuery, useSuspenseQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  getMeOptions,
  getSemesterOverviewOptions,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import { Badge } from "@/components/ui/badge";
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
import { formatInZone, termOf, toLocal, weekStart } from "@/lib/time";

const SEASONS = ["winter", "summer", "fall"];
const termOrder = (term: string) => {
  const [year, season] = term.split("-");
  return Number(year) * 10 + SEASONS.indexOf(season);
};
const termLabel = (term: string) => {
  const [year, season] = term.split("-");
  return `${season[0].toUpperCase()}${season.slice(1)} ${year}`;
};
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
  const thisWeek = weekStart(today);
  const data = overview.data;

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Plan</h1>
          <p className="text-sm text-muted-foreground">
            Every confirmed deadline this term, by week and course.
          </p>
        </div>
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
      </div>
      {overview.isPending && <p>Loading...</p>}
      {overview.isError && <p role="alert">Could not load the plan.</p>}
      {data && data.weeks.length === 0 && (
        <Card>
          <CardContent>
            Nothing confirmed for {termLabel(term)} yet.{" "}
            <Link to="/capture">Capture</Link> an outline or a schedule to fill
            it in.
          </CardContent>
        </Card>
      )}
      {data && data.weeks.length > 0 && (
        <>
          <Card>
            <CardHeader>
              <CardTitle>Weight by course</CardTitle>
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
            <CardContent>
              <Table className="table-fixed">
                <TableHeader>
                  <TableRow>
                    <TableHead className="w-48">When</TableHead>
                    <TableHead className="w-28">Course</TableHead>
                    <TableHead>Item</TableHead>
                    <TableHead className="w-20 text-right">Weight</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.weeks.map((w) => (
                    <Fragment key={w.number}>
                      <TableRow className="bg-muted/50 hover:bg-muted/50">
                        <TableCell colSpan={4} className="font-medium">
                          Week {w.number} · {dayLabel(w.starts_on)}
                          {w.starts_on === thisWeek && (
                            <Badge className="ml-2">This week</Badge>
                          )}
                        </TableCell>
                      </TableRow>
                      {w.courses.flatMap((c) =>
                        c.events.map((e) => (
                          <TableRow key={e.id}>
                            <TableCell className="truncate">
                              {formatInZone(e.when, data.timezone, e.all_day)}
                            </TableCell>
                            <TableCell className="truncate">
                              {c.code ?? "None"}
                            </TableCell>
                            <TableCell className="truncate">
                              <span className="font-medium">{e.title}</span>{" "}
                              <span className="text-muted-foreground capitalize">
                                {e.type}
                              </span>
                            </TableCell>
                            <TableCell className="text-right tabular-nums">
                              {e.weight_pct && `${Number(e.weight_pct)}%`}
                            </TableCell>
                          </TableRow>
                        )),
                      )}
                    </Fragment>
                  ))}
                </TableBody>
              </Table>
            </CardContent>
          </Card>
        </>
      )}
    </div>
  );
}
