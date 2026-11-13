import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  ChevronLeftIcon,
  CircleCheckIcon,
  PlusIcon,
  TriangleAlertIcon,
} from "lucide-react";
import {
  confirmOutlineMutation,
  getGradingSchemeOptions,
  getOutlineOptions,
  listCoursesOptions,
  uploadOutlineMutation,
} from "@studypilot/api-client/react-query";
import type {
  AiPolicy,
  ComponentOut,
  CourseOut,
  OutlineConfirmIn,
  OutlineOut,
  OutlineReview,
} from "@studypilot/api-client";
import { BACK_LINK, PageHeader } from "@/components/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { problemMessage, type Problem } from "@/lib/api";
import { formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";
import { ExtractionProgress } from "@/features/capture/extraction-progress";
import { DropPrompt, FileDrop } from "@/features/materials/file-drop";
import { andList, plural } from "./format";
import { Section } from "./section";
import { TAP, TAP_SELECT } from "./touch";
import {
  draftRows,
  emptyRow,
  rowError,
  toBody,
  weightGap,
  type Row,
} from "./grading-scheme";
import { SchemeRows, WeightTotal } from "./scheme-rows";

const MAX_BYTES = 10 * 1024 * 1024; // API.md 4.2; the server also caps pages at 20

/** OutlineFailed reason codes, shown as `error`. */
const FAILURE: Record<string, string> = {
  budget_exhausted: "This month's AI budget is used up.",
  model_unavailable: "The AI service is unavailable right now.",
  invalid_output: "The AI answer could not be used.",
  course_archived: "The course was archived.",
};

const POLICIES: [AiPolicy, string][] = [
  ["allowed", "Allowed"],
  ["limited", "Limited"],
  ["prohibited", "Not allowed"],
  ["unknown", "Not stated"],
];

/** On the course page: upload the outline PDF, then review it. `replace` once a scheme is set. */
export function OutlineUpload({
  courseId,
  replace,
}: {
  courseId: string;
  replace: boolean;
}) {
  const navigate = useNavigate();
  const upload = useMutation(uploadOutlineMutation());
  const [error, setError] = useState("");
  const [name, setName] = useState("");

  const pick = async (file: File | undefined) => {
    if (!file) return;
    if (file.type !== "application/pdf" && !/\.pdf$/i.test(file.name)) {
      return setError(
        "Upload the outline as a PDF. Save a Word file as PDF first.",
      );
    }
    if (file.size > MAX_BYTES) return setError("Outlines can be up to 10 MB.");
    setError("");
    setName(file.name);
    try {
      const outline = await upload.mutateAsync({
        path: { course_id: courseId },
        body: { file },
      });
      await navigate({ to: "/outlines/$id", params: { id: outline.id } });
    } catch (e) {
      setError(problemMessage(e, "Upload failed. Try again."));
    }
  };

  return (
    <Section
      id="outline"
      title="Course outline"
      description={
        replace
          ? "A newer outline updates the scheme, dates and topics. You review it before anything changes."
          : "Start here. The outline fills in the grading scheme, dated assessments, topics and AI policy. You review everything before it is saved."
      }
    >
      <FileDrop
        id="outline-file"
        label="Outline PDF"
        accept="application/pdf"
        hint="PDF, up to 10 MB"
        disabled={upload.isPending}
        onFile={(f) => void pick(f)}
      >
        {upload.isPending ? (
          `Uploading ${name}...`
        ) : (
          <DropPrompt what="the outline PDF" />
        )}
      </FileDrop>
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </Section>
  );
}

export function OutlineReviewPage({ id }: { id: string }) {
  const outline = useQuery({
    ...getOutlineOptions({ path: { outline_id: id } }),
    // ponytail: polling while extraction runs; SSE also invalidates this query.
    refetchInterval: (query) => {
      const s = query.state.data?.status;
      return s === "received" || s === "extracting" ? 3000 : false;
    },
  });
  const courseId = outline.data?.course_id ?? "";
  const courses = useQuery(listCoursesOptions());
  const scheme = useQuery({
    ...getGradingSchemeOptions({ path: { course_id: courseId } }),
    enabled: Boolean(courseId),
  });
  if (outline.isPending || courses.isPending) return <p>Loading...</p>;
  const course = courses.data?.find((c) => c.id === courseId);
  if (outline.isError || !course) {
    return <p role="alert">Could not load this outline.</p>;
  }
  const o = outline.data;
  const toCourse = (children: React.ReactNode, className?: string) => (
    <Link to="/courses/$id" params={{ id: course.id }} className={className}>
      {children}
    </Link>
  );
  return (
    <div className="grid gap-6">
      <PageHeader
        back={toCourse(
          <>
            <ChevronLeftIcon className="size-4" />
            {course.code}
          </>,
          BACK_LINK,
        )}
        title={`Review outline: ${course.code}`}
        description={
          o.status === "extracted"
            ? "Check each part against the outline and fix what is off. Nothing changes until you save."
            : undefined
        }
      />
      {(o.status === "received" || o.status === "extracting") && (
        <ExtractionProgress title="Reading the outline. This takes about a minute." />
      )}
      {o.status === "failed" && (
        <Alert variant="destructive">
          <AlertTitle>Could not read this outline</AlertTitle>
          <AlertDescription>
            {FAILURE[o.error ?? ""] ?? "Something went wrong."} Upload it again
            from the {toCourse("course page")}.
          </AlertDescription>
        </Alert>
      )}
      {o.status === "confirmed" && (
        <Alert role="status">
          <CircleCheckIcon />
          <AlertTitle>Saved to the course</AlertTitle>
          <AlertDescription>
            Its dated assessments are in your deadlines.{" "}
            {toCourse(`Open ${course.code}`)}
          </AlertDescription>
        </Alert>
      )}
      {o.status === "extracted" && o.review && scheme.data && (
        <ReviewForm
          outline={o}
          review={o.review}
          course={course}
          existing={scheme.data.components}
        />
      )}
      {o.status === "extracted" && scheme.isError && (
        <p role="alert">Could not load the course's grading scheme.</p>
      )}
    </div>
  );
}

/** "Midterm: " for a server error on `events.0.end_at`, so the message names its item. */
function itemOf(field: string, body: OutlineConfirmIn) {
  const [list, n] = field.split(".");
  const name =
    list === "events"
      ? body.events?.[Number(n)]?.title
      : list === "topics"
        ? body.topics?.[Number(n)]?.name
        : undefined;
  return name ? `${name}: ` : "";
}

const flip = (list: boolean[], i: number, value: boolean) =>
  list.map((v, j) => (j === i ? value : v));

const capitalize = (s: string) => s[0].toUpperCase() + s.slice(1);

/** A big tap target: the whole card is the checkbox's label. */
const CHECK_CARD =
  "flex min-h-10 cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors hover:bg-muted/50 has-checked:border-primary/30 has-checked:bg-muted/50 has-focus-visible:ring-3 has-focus-visible:ring-ring/50";
const CHECKBOX = "mt-0.5 size-4 shrink-0 accent-primary outline-none";

function Kept({ n, of }: { n: number; of: number }) {
  return (
    <span className="text-muted-foreground tabular-nums">
      {n} of {of} kept
    </span>
  );
}

function ReviewForm({
  outline,
  review,
  course,
  existing,
}: {
  outline: OutlineOut;
  review: OutlineReview;
  course: CourseOut;
  existing: ComponentOut[];
}) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const confirm = useMutation(confirmOutlineMutation());
  const [rows, setRows] = useState<Row[]>(() =>
    draftRows(review.components, existing),
  );
  // ponytail: dated events and topics are kept or left out, not edited here;
  // a wrong date can be left out and added from Capture.
  const [events, setEvents] = useState(() => review.events.map(() => true));
  const [topics, setTopics] = useState(() => review.topics.map(() => true));
  const [policy, setPolicy] = useState<AiPolicy>(
    // An outline that says nothing about AI keeps the course's policy.
    review.ai_policy_level === "unknown"
      ? (course.ai_policy as AiPolicy)
      : review.ai_policy_level,
  );
  const [policyText, setPolicyText] = useState(review.ai_policy_text ?? "");
  const [useCutoffs, setUseCutoffs] = useState(true);
  const [aids, setAids] = useState(review.allowed_aids ?? "");
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState("");
  const gap = weightGap(rows);
  const invalid = rows.some((r) => rowError(r) !== null);
  const keptEvents = events.filter(Boolean).length;
  const keptTopics = topics.filter(Boolean).length;
  const saves = andList([
    plural(rows.length, "component"),
    ...(review.events.length > 0 ? [plural(keptEvents, "deadline")] : []),
    ...(review.topics.length > 0 ? [plural(keptTopics, "topic")] : []),
  ]);

  const onConfirm = async () => {
    // Empty text and no cutoffs are sent as null, which keeps the course's own values.
    const body: OutlineConfirmIn = {
      components: toBody(rows),
      events: review.events
        .filter((_, i) => events[i])
        .map((e) => ({
          type: e.type,
          title: e.title,
          start_at: e.start_at,
          end_at: e.end_at,
          due_at: e.due_at,
          all_day: e.all_day,
          timezone: e.timezone,
          location: e.location,
          weight_pct: e.weight_pct,
        })),
      topics: review.topics
        .filter((_, i) => topics[i])
        .map((t) => ({
          name: t.name,
          week: t.week,
          description: t.description,
          objectives: t.objectives,
        })),
      ai_policy: policy,
      ai_policy_text: policyText.trim() || null,
      letter_cutoffs: useCutoffs ? review.letter_cutoffs : null,
      allowed_aids: aids.trim() || null,
    };
    setServerErrors({});
    setMessage("");
    try {
      await confirm.mutateAsync({ path: { outline_id: outline.id }, body });
      for (const id of [
        "getOutline",
        "getGradingScheme",
        "getProjection",
        "listCourses",
      ]) {
        void queryClient.invalidateQueries({ queryKey: [{ _id: id }] });
      }
      await navigate({ to: "/courses/$id", params: { id: course.id } });
    } catch (error) {
      const errors = (error as Problem).errors ?? [];
      setServerErrors(
        Object.fromEntries(errors.map((e) => [e.field, e.message])),
      );
      const first = errors[0];
      setMessage(
        !first
          ? problemMessage(error, "Could not save the outline.")
          : first.field.startsWith("components.")
            ? "Fix the rows marked below."
            : `${itemOf(first.field, body)}${first.message}`,
      );
    }
  };

  return (
    <>
      {review.warnings.length > 0 && (
        <Alert role="note">
          <TriangleAlertIcon />
          <AlertTitle>Check these</AlertTitle>
          <AlertDescription>
            <ul className="list-disc pl-4">
              {review.warnings.map((w) => (
                <li key={w}>{w}</li>
              ))}
            </ul>
          </AlertDescription>
        </Alert>
      )}

      <Section
        id="scheme"
        title="Grading scheme"
        description="The parts of the grade, with the outline's words under each one."
      >
        <SchemeRows rows={rows} setRows={setRows} serverErrors={serverErrors} />
        <WeightTotal rows={rows} />
        <Button
          variant="outline"
          className={cn(TAP, "w-full sm:w-fit")}
          onClick={() => setRows([...rows, emptyRow()])}
        >
          <PlusIcon />
          Add component
        </Button>
      </Section>

      {review.events.length > 0 && (
        <Section
          id="events"
          title="Dated assessments"
          description="The checked ones become deadlines in your Study calendar."
          action={<Kept n={keptEvents} of={review.events.length} />}
        >
          <ul className="grid gap-2">
            {review.events.map((e, i) => {
              const when = e.start_at
                ? formatInZone(e.start_at, e.timezone, e.all_day)
                : e.due_at
                  ? `Due ${formatInZone(e.due_at, e.timezone, e.all_day)}`
                  : "No date";
              return (
                <li key={i}>
                  <label className={CHECK_CARD}>
                    <input
                      type="checkbox"
                      className={CHECKBOX}
                      aria-labelledby={`outline-event-${i}`}
                      aria-describedby={`outline-event-${i}-more`}
                      checked={events[i]}
                      onChange={(ev) =>
                        setEvents(flip(events, i, ev.target.checked))
                      }
                    />
                    <span className="grid min-w-0 gap-0.5">
                      <span id={`outline-event-${i}`} className="font-medium">
                        {e.title}
                      </span>
                      <span id={`outline-event-${i}-more`} className="grid">
                        <span className="text-muted-foreground">
                          {[
                            capitalize(e.type),
                            when,
                            e.weight_pct !== null && `${Number(e.weight_pct)}%`,
                          ]
                            .filter(Boolean)
                            .join(" · ")}
                        </span>
                        {e.ambiguity && (
                          <span className="text-amber-700 dark:text-amber-400">
                            {e.ambiguity}
                          </span>
                        )}
                        {e.source.quote && (
                          <span className="text-muted-foreground italic wrap-break-word">
                            "{e.source.quote}"
                          </span>
                        )}
                      </span>
                    </span>
                  </label>
                </li>
              );
            })}
          </ul>
        </Section>
      )}

      {review.topics.length > 0 && (
        <Section
          id="topics"
          title="Topics"
          description="The checked ones become the course's topics."
          action={<Kept n={keptTopics} of={review.topics.length} />}
        >
          <ul className="grid gap-2 sm:grid-cols-2">
            {review.topics.map((t, i) => (
              <li key={i} className="grid">
                <label className={CHECK_CARD}>
                  <input
                    type="checkbox"
                    className={CHECKBOX}
                    checked={topics[i]}
                    onChange={(ev) =>
                      setTopics(flip(topics, i, ev.target.checked))
                    }
                  />
                  <span className="grid gap-0.5">
                    <span className="font-medium">{t.name}</span>
                    {(t.week != null || Boolean(t.objectives?.length)) && (
                      <span className="text-muted-foreground">
                        {[
                          t.week != null && `Week ${t.week}`,
                          t.objectives?.length &&
                            plural(t.objectives.length, "objective"),
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </Section>
      )}

      <Section
        id="policy"
        title="Course policy"
        description="AI use, letter cutoffs and the aids allowed in exams."
      >
        <div className="grid gap-4 sm:max-w-xl">
          <div className="grid gap-1.5">
            <Label htmlFor="ai-policy">AI use</Label>
            <NativeSelect
              id="ai-policy"
              className={cn("w-full sm:w-56", TAP_SELECT)}
              value={policy}
              onChange={(e) => setPolicy(e.target.value as AiPolicy)}
            >
              {POLICIES.map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="ai-policy-text">Policy as written</Label>
            <Textarea
              id="ai-policy-text"
              rows={3}
              value={policyText}
              onChange={(e) => setPolicyText(e.target.value)}
            />
          </div>
          {review.letter_cutoffs ? (
            <label className={CHECK_CARD}>
              <input
                type="checkbox"
                className={CHECKBOX}
                checked={useCutoffs}
                onChange={(e) => setUseCutoffs(e.target.checked)}
              />
              <span>
                Use these letter cutoffs:{" "}
                {review.letter_cutoffs
                  .map((c) => `${c.letter} ${Number(c.min_pct)}%`)
                  .join(", ")}
              </span>
            </label>
          ) : (
            <p className="text-muted-foreground">
              No letter cutoffs in the outline. The course keeps its own, or the
              institution default.
            </p>
          )}
          <div className="grid gap-1.5">
            <Label htmlFor="aids">Allowed aids</Label>
            <Input
              id="aids"
              className={TAP}
              placeholder="Not stated"
              value={aids}
              onChange={(e) => setAids(e.target.value)}
            />
          </div>
        </div>
      </Section>

      {/* Sticky, so the save and the reason it is blocked stay in reach on a long form. */}
      <div className="sticky bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-10 max-md:bottom-[calc(4.25rem_+_env(safe-area-inset-bottom))] flex flex-col gap-3 rounded-xl bg-background/95 p-3 text-sm shadow-lg ring-1 ring-foreground/10 backdrop-blur-sm sm:flex-row sm:items-center sm:justify-between sm:px-4">
        <div className="min-w-0">
          <p
            id="outline-save-status"
            role="status"
            className={cn(
              "font-medium",
              (gap || message) && "text-destructive",
            )}
          >
            {gap || message}
          </p>
          {!gap && !message && (
            <p className="text-muted-foreground">
              Saves {saves} to {course.code}.
            </p>
          )}
        </div>
        <Button
          className="h-11 w-full shrink-0 sm:h-9 sm:w-auto"
          aria-describedby="outline-save-status"
          disabled={Boolean(gap) || invalid || confirm.isPending}
          onClick={() => void onConfirm()}
        >
          {confirm.isPending ? "Saving..." : "Save to course"}
        </Button>
      </div>
    </>
  );
}
