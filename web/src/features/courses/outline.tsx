import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { LoaderCircleIcon, TriangleAlertIcon } from "lucide-react";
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
import { DropPrompt, FileDrop } from "@/features/materials/file-drop";
import { Section } from "./section";
import {
  draftRows,
  emptyRow,
  rowError,
  toBody,
  weightGap,
  type Row,
} from "./grading-scheme";
import { SchemeRows } from "./scheme-rows";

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
  return (
    <div className="grid gap-4">
      <Link
        to="/courses/$id"
        params={{ id: course.id }}
        className="w-fit text-sm text-muted-foreground hover:text-foreground"
      >
        Back to {course.code}
      </Link>
      <h1 className="text-xl font-semibold">Review outline: {course.code}</h1>
      {(o.status === "received" || o.status === "extracting") && (
        <p className="flex items-center gap-2 text-sm" aria-live="polite">
          <LoaderCircleIcon className="size-4 animate-spin" />
          Reading the outline. This takes about a minute.
        </p>
      )}
      {o.status === "failed" && (
        <Alert variant="destructive">
          <AlertTitle>Could not read this outline</AlertTitle>
          <AlertDescription>
            {FAILURE[o.error ?? ""] ?? "Something went wrong."} Upload it again
            from the course page.
          </AlertDescription>
        </Alert>
      )}
      {o.status === "confirmed" && (
        <Alert role="status">
          <AlertTitle>Saved to the course</AlertTitle>
          <AlertDescription>
            Its dated assessments are in your deadlines.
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
        <Alert>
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

      <section aria-labelledby="scheme">
        <h2 id="scheme" className="mb-2 font-medium">
          Grading scheme
        </h2>
        <SchemeRows rows={rows} setRows={setRows} serverErrors={serverErrors} />
        <ul className="mt-2 grid gap-1 text-xs text-muted-foreground">
          {review.components.map(
            (c, i) =>
              c.source.quote && (
                <li key={i}>
                  {c.name}: "{c.source.quote}"
                  {c.source.page && ` (page ${c.source.page})`}
                </li>
              ),
          )}
        </ul>
        <Button
          variant="outline"
          className="mt-3"
          onClick={() => setRows([...rows, emptyRow()])}
        >
          Add component
        </Button>
      </section>

      {review.events.length > 0 && (
        <section aria-labelledby="events">
          <h2 id="events" className="mb-1 font-medium">
            Dated assessments
          </h2>
          <p className="mb-2 text-sm text-muted-foreground">
            The checked ones become deadlines in your Study calendar.
          </p>
          <ul className="grid gap-2">
            {review.events.map((e, i) => (
              <li key={i}>
                <label className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={events[i]}
                    onChange={(ev) =>
                      setEvents(flip(events, i, ev.target.checked))
                    }
                  />
                  <span>
                    {e.title} ({e.type}),{" "}
                    {formatInZone(
                      e.start_at ?? e.due_at ?? "",
                      e.timezone,
                      e.all_day,
                    )}
                    {e.weight_pct !== null && `, ${Number(e.weight_pct)}%`}
                    {e.ambiguity && (
                      <span className="block text-amber-700 dark:text-amber-400">
                        {e.ambiguity}
                      </span>
                    )}
                    {e.source.quote && (
                      <span className="block text-muted-foreground">
                        "{e.source.quote}"
                      </span>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      )}

      {review.topics.length > 0 && (
        <section aria-labelledby="topics">
          <h2 id="topics" className="mb-2 font-medium">
            Topics
          </h2>
          <ul className="grid gap-1">
            {review.topics.map((t, i) => (
              <li key={i}>
                <label className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    className="mt-1"
                    checked={topics[i]}
                    onChange={(ev) =>
                      setTopics(flip(topics, i, ev.target.checked))
                    }
                  />
                  <span>
                    {t.week != null && `Week ${t.week}: `}
                    {t.name}
                    {t.objectives?.length
                      ? ` (${t.objectives.length} objectives)`
                      : ""}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="policy" className="grid max-w-xl gap-3">
        <h2 id="policy" className="font-medium">
          Course policy
        </h2>
        <div className="grid gap-1">
          <Label htmlFor="ai-policy">AI use</Label>
          <NativeSelect
            id="ai-policy"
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
        <div className="grid gap-1">
          <Label htmlFor="ai-policy-text">Policy as written</Label>
          <Textarea
            id="ai-policy-text"
            rows={3}
            value={policyText}
            onChange={(e) => setPolicyText(e.target.value)}
          />
        </div>
        {review.letter_cutoffs ? (
          <label className="flex items-start gap-2 text-sm">
            <input
              type="checkbox"
              className="mt-1"
              checked={useCutoffs}
              onChange={(e) => setUseCutoffs(e.target.checked)}
            />
            Use these letter cutoffs:{" "}
            {review.letter_cutoffs
              .map((c) => `${c.letter} ${Number(c.min_pct)}%`)
              .join(", ")}
          </label>
        ) : (
          <p className="text-sm text-muted-foreground">
            No letter cutoffs in the outline. The course keeps its own, or the
            institution default.
          </p>
        )}
        <div className="grid gap-1">
          <Label htmlFor="aids">Allowed aids</Label>
          <Input
            id="aids"
            value={aids}
            onChange={(e) => setAids(e.target.value)}
          />
        </div>
      </section>

      <div className="flex flex-wrap items-center gap-3">
        <Button
          disabled={Boolean(gap) || invalid || confirm.isPending}
          onClick={() => void onConfirm()}
        >
          Save to course
        </Button>
        <span
          role="status"
          className={gap ? "text-sm text-destructive" : "text-sm"}
        >
          {gap || message}
        </span>
      </div>
    </>
  );
}
