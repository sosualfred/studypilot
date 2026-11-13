import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  CheckIcon,
  ChevronDownIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  PencilIcon,
  RotateCcwIcon,
  TriangleAlertIcon,
  XIcon,
} from "lucide-react";
import { toast } from "sonner";
import {
  confirmCaptureMutation,
  getCaptureOptions,
  getCaptureQueryKey,
  getMeOptions,
  listAcademicEventsOptions,
  listCoursesOptions,
  listMaterialsOptions,
  retryCaptureMutation,
} from "@studypilot/api-client/react-query";
import type {
  AcademicEventOut,
  CandidateOut,
  CaptureDetail,
  CaptureKind,
  CaptureStatus,
  CourseOut,
  Decision,
  EventFields,
} from "@studypilot/api-client";
import { BACK_LINK, PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardFooter,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage } from "@/lib/api";
import { formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";
import { andList } from "@/features/courses/format";
import { TAP, TAP_ICON, TAP_SELECT } from "@/features/courses/touch";
import { ExtractionProgress } from "./extraction-progress";
import { STATUS_LABEL, whenLabel } from "./format";
import {
  EVENT_TYPES,
  LOW_CONFIDENCE,
  isHighConfidence,
  parseCandidate,
  toForm,
  type CandidateForm,
  type FormErrors,
} from "./review";

type Outcome = "confirmed" | "rejected" | "merged";

/** CaptureFailed reason codes, shown as `error_code`. */
const FAILURE: Record<string, string> = {
  budget_exhausted: "This month's capture budget is used up.",
  model_unavailable: "The AI service is unavailable right now.",
  invalid_output: "The AI answer could not be used.",
};

const KIND_LABEL: Record<CaptureKind, string> = {
  image: "Image",
  pdf: "PDF",
  text: "Pasted text",
};

const STATUS_VARIANT: Record<
  CaptureStatus,
  "secondary" | "outline" | "destructive"
> = {
  received: "outline",
  extracting: "outline",
  extracted: "secondary",
  failed: "destructive",
};

export function CaptureDetailPage({ id }: { id: string }) {
  const { data, isPending, isError } = useQuery({
    ...getCaptureOptions({ path: { capture_id: id } }),
    // ponytail: polling while extraction runs; SSE (P0-14) also invalidates this query.
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === "received" || s === "extracting" ? 3000 : false;
    },
  });
  if (isPending) return <p>Loading...</p>;
  if (isError) return <p role="alert">Could not load this capture.</p>;
  return <Review key={data.id} capture={data} />;
}

function Review({ capture }: { capture: CaptureDetail }) {
  const queryClient = useQueryClient();
  const me = useQuery(getMeOptions());
  const courses = useQuery(listCoursesOptions());
  const code = courses.data?.find((c) => c.id === capture.course_id)?.code;
  // A capture read from a course material (M-21) names it; the course's list has its title.
  const materials = useQuery({
    ...listMaterialsOptions({ path: { course_id: capture.course_id ?? "" } }),
    enabled: Boolean(capture.material_id && capture.course_id),
  });
  const material = materials.data?.find((m) => m.id === capture.material_id);
  const { candidates } = capture;
  const [forms, setForms] = useState<Record<string, CandidateForm>>({});
  const [errors, setErrors] = useState<Record<string, FormErrors>>({});
  const [outcome, setOutcome] = useState<Record<string, Outcome>>({});
  const [active, setActive] = useState<string | null>(null);
  const [page, setPage] = useState(1);
  const related = useQuery({
    ...listAcademicEventsOptions({ query: { status: "confirmed" } }),
    enabled: candidates.some((c) => c.possible_duplicate_of || c.supersedes_id),
  });

  const retry = useMutation({
    ...retryCaptureMutation(),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: getCaptureQueryKey({ path: { capture_id: capture.id } }),
      }),
    onError: (e) => toast.error(problemMessage(e, "Could not retry.")),
  });
  const decide = useMutation({
    ...confirmCaptureMutation(),
    onSuccess: (r) => {
      setOutcome((o) => ({
        ...o,
        ...Object.fromEntries([
          ...r.confirmed.map((id) => [id, "confirmed"]),
          ...r.rejected.map((id) => [id, "rejected"]),
          ...r.merged.map((m) => [m.candidate_id, "merged"]),
        ]),
      }));
      for (const id of [
        "getCapture",
        "listAcademicEvents",
        "getSemesterOverview",
      ]) {
        void queryClient.invalidateQueries({ queryKey: [{ _id: id }] });
      }
    },
    onError: (e) =>
      toast.error(problemMessage(e, "Could not save. Try again.")),
  });

  const formOf = (c: CandidateOut) => forms[c.id] ?? toForm(c);
  const edit = <K extends keyof CandidateForm>(
    c: CandidateOut,
    key: K,
    value: CandidateForm[K],
  ) =>
    setForms((f) => ({
      ...f,
      [c.id]: { ...(f[c.id] ?? toForm(c)), [key]: value },
    }));

  // All or nothing on the server: one bad decision (409 once reviewed) changes nothing.
  const send = (decisions: Decision[]) =>
    decide.mutate({ path: { capture_id: capture.id }, body: { decisions } });
  /** Fields for each valid card; invalid cards get their errors shown instead. */
  const validated = (list: CandidateOut[]) => {
    const next = { ...errors };
    const valid: { c: CandidateOut; fields: EventFields }[] = [];
    for (const c of list) {
      const r = parseCandidate(formOf(c), c.timezone);
      if ("errors" in r) {
        next[c.id] = r.errors;
      } else {
        delete next[c.id];
        valid.push({ c, fields: r.fields });
      }
    }
    setErrors(next);
    return valid;
  };
  const confirm = (list: CandidateOut[]) => {
    const valid = validated(list);
    if (valid.length) {
      send(
        valid.map(({ c, fields }) => ({
          candidate_id: c.id,
          action: "confirm",
          fields,
        })),
      );
    }
  };
  const act = (c: CandidateOut, action: Decision["action"]) => {
    if (action === "confirm") return confirm([c]);
    if (action === "reject") return send([{ candidate_id: c.id, action }]);
    const [valid] = validated([c]);
    if (valid && c.possible_duplicate_of) {
      send([
        {
          candidate_id: c.id,
          action,
          target_event_id: c.possible_duplicate_of,
          // A merge applies the dates, place and weight; the target keeps its own title.
          fields: { ...valid.fields, title: undefined },
        },
      ]);
    }
  };
  const activate = (c: CandidateOut) => {
    setActive(c.id);
    if (c.source.page) setPage(c.source.page);
  };

  const open = candidates.filter(
    (c) => c.status === "candidate" && !outcome[c.id],
  );
  const high = open.filter(isHighConfidence);
  const zones = [...new Set(open.map((c) => c.timezone))].join(", ");
  const working =
    capture.status === "received" || capture.status === "extracting";
  const showSource =
    capture.kind === "image" ||
    (capture.kind === "pdf" && capture.status === "extracted");

  return (
    <div className="grid gap-6">
      <PageHeader
        back={
          // Captured from a course page; older captures may have no course.
          capture.course_id ? (
            <Link
              to="/courses/$id"
              params={{ id: capture.course_id }}
              className={BACK_LINK}
            >
              <ChevronLeftIcon className="size-4" />
              {code ?? "Course"}
            </Link>
          ) : (
            <Link to="/courses" className={BACK_LINK}>
              <ChevronLeftIcon className="size-4" />
              Courses
            </Link>
          )
        }
        title="Review capture"
        description={
          <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span aria-live="polite">
              <Badge variant={STATUS_VARIANT[capture.status]}>
                {STATUS_LABEL[capture.status]}
              </Badge>
            </span>
            {capture.material_id ? (
              <span>
                From{" "}
                <a
                  href={`/api/materials/${capture.material_id}/file`}
                  target="_blank"
                  rel="noreferrer"
                  className="underline underline-offset-4"
                >
                  {material?.title ?? "a course material"}
                </a>
              </span>
            ) : (
              KIND_LABEL[capture.kind]
            )}{" "}
            ·{" "}
            {formatInZone(
              capture.created_at,
              me.data?.user.timezone ?? "America/Toronto",
            )}
          </span>
        }
      />
      <div
        className={cn(
          "grid items-start gap-6",
          showSource && "lg:grid-cols-[minmax(0,5fr)_minmax(0,6fr)]",
        )}
      >
        {showSource && (
          // On a phone the deadlines come first and the source follows them.
          <SourceView
            className="order-last lg:order-none"
            capture={capture}
            page={page}
            setPage={setPage}
            active={active}
            decided={(c) => !open.includes(c)}
            onPick={(c) => {
              activate(c);
              document
                .getElementById(`candidate-${c.id}`)
                ?.scrollIntoView?.({ behavior: "smooth", block: "nearest" });
            }}
          />
        )}
        <div className="grid gap-4">
          {working && (
            <ExtractionProgress
              title={
                capture.status === "received"
                  ? "Waiting to start reading. This takes a few seconds."
                  : "Reading your capture. Deadlines show up here in a moment."
              }
            />
          )}
          {capture.status === "failed" && (
            <Alert variant="destructive">
              <AlertTitle>Could not read this capture</AlertTitle>
              <AlertDescription className="grid gap-3">
                <p>
                  {FAILURE[capture.error_code ?? ""] ?? "Something went wrong."}{" "}
                  Try again, or paste the text instead.
                </p>
                {capture.error_code && (
                  <p className="text-xs">Code: {capture.error_code}</p>
                )}
                <Button
                  variant="outline"
                  className={cn(TAP, "w-full sm:w-fit")}
                  disabled={retry.isPending}
                  onClick={() =>
                    retry.mutate({ path: { capture_id: capture.id } })
                  }
                >
                  <RotateCcwIcon />
                  Retry
                </Button>
              </AlertDescription>
            </Alert>
          )}
          {capture.nothing_found_reason && (
            <Alert role="status">
              <AlertTitle>No deadlines found</AlertTitle>
              <AlertDescription>
                {capture.nothing_found_reason}
              </AlertDescription>
            </Alert>
          )}
          {open.length > 0 && (
            <div className="grid gap-2 sm:flex sm:flex-wrap sm:items-center sm:justify-between">
              <p className="text-sm text-muted-foreground">
                {open.length} to review. Times are in {zones}.
              </p>
              {high.length > 0 && (
                <Button
                  variant="secondary"
                  className={TAP}
                  disabled={decide.isPending}
                  onClick={() => confirm(high)}
                >
                  <CheckIcon />
                  Confirm {high.length} high-confidence
                </Button>
              )}
            </div>
          )}
          {candidates.map((c, i) => (
            <CandidateCard
              key={c.id}
              c={c}
              n={i + 1}
              form={formOf(c)}
              errors={errors[c.id] ?? {}}
              done={
                outcome[c.id] ?? (c.status === "candidate" ? null : c.status)
              }
              active={active === c.id}
              busy={decide.isPending}
              courses={courses.data ?? []}
              related={related.data ?? []}
              onEdit={(key, value) => edit(c, key, value)}
              onActivate={() => activate(c)}
              onDecide={(action) => act(c, action)}
            />
          ))}
          {candidates.length > 0 && open.length === 0 && (
            <Alert role="status">
              <CheckIcon />
              <AlertTitle>All reviewed</AlertTitle>
              <AlertDescription>
                Confirmed deadlines show up{" "}
                {capture.course_id && (
                  <>
                    on the{" "}
                    <Link to="/courses/$id" params={{ id: capture.course_id }}>
                      {code ?? "course"}
                    </Link>{" "}
                    page,{" "}
                  </>
                )}
                on <Link to="/">Home</Link> and in <Link to="/plan">Plan</Link>.
              </AlertDescription>
            </Alert>
          )}
        </div>
      </div>
    </div>
  );
}

function SourceView({
  className,
  capture,
  page,
  setPage,
  active,
  decided,
  onPick,
}: {
  className?: string;
  capture: CaptureDetail;
  page: number;
  setPage: (page: number) => void;
  active: string | null;
  decided: (c: CandidateOut) => boolean;
  onPick: (c: CandidateOut) => void;
}) {
  const pdf = capture.kind === "pdf";
  const pages = capture.page_count ?? 1;
  const src = pdf
    ? `/api/captures/${capture.id}/pages/${page}`
    : `/api/captures/${capture.id}/file`;
  return (
    <figure className={cn("grid gap-2 lg:sticky lg:top-6", className)}>
      <div className="relative">
        <img
          src={src}
          alt={pdf ? `Page ${page} of the capture` : "The captured image"}
          className="block w-full rounded-lg border bg-muted"
        />
        {capture.candidates.map((c, i) => {
          const box = c.source.bbox;
          if (!box || (pdf && (c.source.page ?? 1) !== page)) return null;
          const [x0, y0, x1, y1] = box;
          return (
            <button
              key={c.id}
              type="button"
              aria-label={`Show candidate ${i + 1}: ${c.title}`}
              onClick={() => onPick(c)}
              className={cn(
                "absolute rounded-sm border-2 transition-colors outline-none focus-visible:ring-3 focus-visible:ring-ring/50",
                c.id === active
                  ? "border-primary bg-primary/15"
                  : decided(c)
                    ? "border-muted-foreground/30"
                    : "border-amber-500/80 hover:bg-amber-500/15",
              )}
              style={{
                left: `${x0 * 100}%`,
                top: `${y0 * 100}%`,
                width: `${(x1 - x0) * 100}%`,
                height: `${(y1 - y0) * 100}%`,
              }}
            >
              <span className="absolute -top-2 -left-2 grid size-4 place-items-center rounded-full bg-primary text-[10px] font-medium text-primary-foreground">
                {i + 1}
              </span>
            </button>
          );
        })}
      </div>
      {pdf && pages > 1 && (
        <figcaption className="flex items-center justify-center gap-2 text-sm">
          <Button
            variant="outline"
            size="icon"
            className={TAP_ICON}
            aria-label="Previous page"
            disabled={page <= 1}
            onClick={() => setPage(page - 1)}
          >
            <ChevronLeftIcon />
          </Button>
          Page {page} of {pages}
          <Button
            variant="outline"
            size="icon"
            className={TAP_ICON}
            aria-label="Next page"
            disabled={page >= pages}
            onClick={() => setPage(page + 1)}
          >
            <ChevronRightIcon />
          </Button>
        </figcaption>
      )}
    </figure>
  );
}

const DONE_LABEL: Record<Outcome | "cancelled", string> = {
  confirmed: "Confirmed",
  rejected: "Discarded",
  merged: "Merged",
  cancelled: "Cancelled",
};

/** Confidence keys as words, for "Check weight and start". */
const FIELD_NAME: Record<string, string> = {
  type: "type",
  title: "title",
  start: "start",
  end: "end",
  due: "due date",
  location: "location",
  weight_pct: "weight",
};

type TextKey = Exclude<keyof CandidateForm, "type" | "all_day">;

function CandidateCard({
  c,
  n,
  form,
  errors,
  done,
  active,
  busy,
  courses,
  related,
  onEdit,
  onActivate,
  onDecide,
}: {
  c: CandidateOut;
  n: number;
  form: CandidateForm;
  errors: FormErrors;
  done: Outcome | "cancelled" | null;
  active: boolean;
  busy: boolean;
  courses: CourseOut[];
  related: AcademicEventOut[];
  onEdit: <K extends keyof CandidateForm>(
    key: K,
    value: CandidateForm[K],
  ) => void;
  onActivate: () => void;
  onDecide: (action: Decision["action"]) => void;
}) {
  const id = (key: string) => `${c.id}-${key}`;
  const conf = c.field_confidence;
  const bind = (key: TextKey) => ({
    id: id(key),
    value: form[key],
    onChange: (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) =>
      onEdit(key, e.target.value),
  });
  const describe = (eventId: string, fallback: string) => {
    const e = related.find((r) => r.id === eventId);
    const when = e && (e.due_at ?? e.start_at);
    return e && when
      ? `"${e.title}" on ${formatInZone(when, e.timezone, true)}`
      : fallback;
  };
  const course = courses.find((x) => x.id === form.course_id)?.code;
  // The scannable line: what, when, which course, where and how much it counts.
  const summary = [
    form.type[0].toUpperCase() + form.type.slice(1),
    whenLabel(form),
    course ?? "No course",
    form.location.trim(),
    form.weight_pct.trim() && `${Number(form.weight_pct) || form.weight_pct}%`,
  ]
    .filter(Boolean)
    .join(" · ");

  if (done) {
    return (
      <Card id={`candidate-${c.id}`} size="sm">
        <CardContent className="flex items-center gap-2">
          <Num n={n} />
          <span className="min-w-0 flex-1">
            <span className="block truncate font-medium">{form.title}</span>
            <span className="block truncate text-xs text-muted-foreground">
              {summary}
            </span>
          </span>
          <Badge variant="secondary">
            {done === "confirmed" && <CheckIcon />}
            {DONE_LABEL[done]}
          </Badge>
        </CardContent>
      </Card>
    );
  }

  const low = Object.entries(conf)
    .filter(([key, v]) => key in FIELD_NAME && v < LOW_CONFIDENCE)
    .map(([key]) => FIELD_NAME[key]);
  // Opened when something needs a look; a confident candidate stays one tap from Confirm.
  const attention =
    low.length > 0 ||
    Boolean(c.ambiguity || c.possible_duplicate_of || c.supersedes_id) ||
    Object.keys(errors).length > 0;

  const when = (key: "start" | "end" | "due", label: string) => (
    <div className="grid gap-1.5">
      <FieldLabel htmlFor={id(`${key}_date`)} confidence={conf[key]}>
        {label}
      </FieldLabel>
      <div className="flex gap-2">
        <Input
          type="date"
          className={cn(TAP, "min-w-0 flex-1")}
          {...bind(`${key}_date`)}
        />
        <Input
          type="time"
          aria-label={`${label} time`}
          className={cn(TAP, "w-32")}
          disabled={form.all_day}
          {...bind(`${key}_time`)}
        />
      </div>
      <FieldError message={errors[key]} />
    </div>
  );

  return (
    <Card
      id={`candidate-${c.id}`}
      role="group"
      aria-label={`Candidate ${n}`}
      onFocus={onActivate}
      className={cn(active && "ring-2 ring-primary")}
    >
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Num n={n} />
          <span className="min-w-0 wrap-break-word">
            {form.title || "Untitled"}
          </span>
        </CardTitle>
        {isHighConfidence(c) ? (
          <CardAction>
            <Badge variant="secondary">High confidence</Badge>
          </CardAction>
        ) : (
          low.length > 0 && (
            <CardAction>
              <Badge variant="outline" className={AMBER_BADGE}>
                Check {andList(low)}
              </Badge>
            </CardAction>
          )
        )}
        <CardDescription className="text-foreground">{summary}</CardDescription>
      </CardHeader>
      <CardContent className="grid gap-3">
        {c.source.quote && (
          <blockquote className="rounded-r-md border-l-2 border-primary/30 bg-muted/50 py-1.5 pr-2 pl-3 text-muted-foreground italic wrap-break-word">
            {c.source.quote}
          </blockquote>
        )}
        {c.supersedes_id && (
          <Note>
            This updates{" "}
            {describe(c.supersedes_id, "an event you confirmed before")}.
            Confirming applies the change.
          </Note>
        )}
        {c.possible_duplicate_of && (
          <Note>
            Looks like{" "}
            {describe(c.possible_duplicate_of, "an event you already have")}.
            Merge it, or confirm it as a new event.
          </Note>
        )}
        {c.ambiguity && <Note>Check: {c.ambiguity}</Note>}
        {conf.source !== undefined && conf.source < LOW_CONFIDENCE && (
          <Note>
            This text was not found on the page, so the highlight may be off.
          </Note>
        )}
        <div className="grid gap-1.5">
          <Label htmlFor={id("course_id")}>Course</Label>
          <NativeSelect
            className={cn("w-full sm:w-64", TAP_SELECT)}
            {...bind("course_id")}
          >
            <NativeSelectOption value="">No course</NativeSelectOption>
            {courses.map((course) => (
              <NativeSelectOption key={course.id} value={course.id}>
                {course.code}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <details open={attention} className="group rounded-lg border">
          <summary className="flex min-h-10 cursor-pointer list-none items-center gap-2 rounded-lg px-3 font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 [&::-webkit-details-marker]:hidden">
            <PencilIcon className="size-4 text-muted-foreground" />
            Edit details
            <ChevronDownIcon className="ml-auto size-4 text-muted-foreground transition-transform group-open:rotate-180" />
          </summary>
          <div className="grid gap-3 border-t p-3">
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <FieldLabel htmlFor={id("type")} confidence={conf.type}>
                  Type
                </FieldLabel>
                <NativeSelect
                  id={id("type")}
                  className={cn("w-full", TAP_SELECT)}
                  value={form.type}
                  onChange={(e) =>
                    onEdit("type", e.target.value as CandidateForm["type"])
                  }
                >
                  {EVENT_TYPES.map((t) => (
                    <NativeSelectOption key={t} value={t}>
                      {t[0].toUpperCase() + t.slice(1)}
                    </NativeSelectOption>
                  ))}
                </NativeSelect>
              </div>
              <div className="grid gap-1.5">
                <FieldLabel htmlFor={id("title")} confidence={conf.title}>
                  Title
                </FieldLabel>
                <Input className={TAP} {...bind("title")} />
                <FieldError message={errors.title} />
              </div>
            </div>
            {when("start", "Start")}
            {when("end", "End")}
            {when("due", "Due")}
            <label className="flex min-h-10 w-fit items-center gap-2 text-sm font-medium sm:min-h-8">
              <input
                id={id("all_day")}
                type="checkbox"
                className="size-4 accent-primary"
                checked={form.all_day}
                onChange={(e) => onEdit("all_day", e.target.checked)}
              />
              All day
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <div className="grid gap-1.5">
                <FieldLabel htmlFor={id("location")} confidence={conf.location}>
                  Location
                </FieldLabel>
                <Input className={TAP} {...bind("location")} />
              </div>
              <div className="grid gap-1.5">
                <FieldLabel
                  htmlFor={id("weight_pct")}
                  confidence={conf.weight_pct}
                >
                  Weight %
                </FieldLabel>
                <Input
                  inputMode="decimal"
                  className={TAP}
                  {...bind("weight_pct")}
                />
                <FieldError message={errors.weight_pct} />
              </div>
            </div>
          </div>
        </details>
      </CardContent>
      <CardFooter className="flex flex-wrap gap-2 *:flex-1 sm:justify-end sm:*:flex-none">
        <Button
          variant="outline"
          className={TAP}
          disabled={busy}
          onClick={() => onDecide("reject")}
        >
          <XIcon />
          Discard
        </Button>
        {c.possible_duplicate_of ? (
          <>
            <Button
              variant="outline"
              className={TAP}
              disabled={busy}
              onClick={() => onDecide("confirm")}
            >
              Confirm as new
            </Button>
            <Button
              className={TAP}
              disabled={busy}
              onClick={() => onDecide("merge")}
            >
              Merge
            </Button>
          </>
        ) : (
          <Button
            className={TAP}
            disabled={busy}
            onClick={() => onDecide("confirm")}
          >
            <CheckIcon />
            Confirm
          </Button>
        )}
      </CardFooter>
    </Card>
  );
}

const AMBER_BADGE =
  "border-amber-300 bg-amber-50 text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-200";

function Num({ n }: { n: number }) {
  return (
    <span className="grid size-5 shrink-0 place-items-center rounded-full bg-muted text-xs font-medium">
      {n}
    </span>
  );
}

function FieldLabel({
  htmlFor,
  confidence,
  children,
}: {
  htmlFor: string;
  confidence?: number;
  children: React.ReactNode;
}) {
  const low = confidence !== undefined && confidence < LOW_CONFIDENCE;
  return (
    <div className="flex items-center gap-2">
      <Label htmlFor={htmlFor}>{children}</Label>
      {confidence !== undefined && (
        <Badge
          variant="outline"
          data-low={low || undefined}
          className={cn("text-muted-foreground", low && AMBER_BADGE)}
        >
          <span className="sr-only">Confidence </span>
          {Math.round(confidence * 100)}%
        </Badge>
      )}
    </div>
  );
}

function FieldError({ message }: { message?: string }) {
  return message ? (
    <p role="alert" className="text-sm text-destructive">
      {message}
    </p>
  ) : null;
}

function Note({ children }: { children: React.ReactNode }) {
  return (
    <Alert
      role="note"
      className="border-amber-300 bg-amber-50 text-amber-950 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-100"
    >
      <TriangleAlertIcon />
      <AlertDescription className="text-amber-950 dark:text-amber-100">
        {children}
      </AlertDescription>
    </Alert>
  );
}
