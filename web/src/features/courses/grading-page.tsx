import { useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  ChevronLeftIcon,
  CircleAlertIcon,
  CircleCheckIcon,
  NotebookTextIcon,
  PlusIcon,
  Trash2Icon,
} from "lucide-react";
import {
  deleteResultMutation,
  getGradingSchemeOptions,
  getProjectionOptions,
  listCoursesOptions,
  listResultsOptions,
  recordResultMutation,
  setGradingSchemeMutation,
} from "@studypilot/api-client/react-query";
import type {
  Assumption,
  ComponentOut,
  CourseOut,
  LetterNeed,
  ResultOut,
} from "@studypilot/api-client";
import { BACK_LINK, PageHeader } from "@/components/page-header";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage, type Problem } from "@/lib/api";
import { cn } from "@/lib/utils";
import { DeadlinesSection } from "@/features/capture/deadlines-section";
import { ReviewLink } from "@/features/learning/review-page";
import { MaterialsSection } from "@/features/materials/materials-section";
import { plural, termLabel } from "./format";
import { OutlineUpload } from "./outline";
import { SchemeRows } from "./scheme-rows";
import { Section } from "./section";
import { TopicsSection } from "./topics-section";
import { TAP, TAP_ICON, TAP_SELECT } from "./touch";
import {
  emptyRow,
  isBlank,
  rowError,
  toBody,
  toRows,
  weightGap,
  type Row,
} from "./grading-scheme";

/** Everything grading-related goes stale together (API.md section 6). */
function useRefreshGrades() {
  const queryClient = useQueryClient();
  return () =>
    Promise.all(
      ["getGradingScheme", "listResults", "getProjection"].map((id) =>
        queryClient.invalidateQueries({ queryKey: [{ _id: id }] }),
      ),
    );
}

function BackToCourses() {
  return (
    <Link to="/courses" className={BACK_LINK}>
      <ChevronLeftIcon className="size-4" />
      Courses
    </Link>
  );
}

export function GradingPage({ id }: { id: string }) {
  const courses = useQuery(listCoursesOptions());
  const scheme = useQuery(getGradingSchemeOptions({ path: { course_id: id } }));
  const course = courses.data?.find((c) => c.id === id);
  if (courses.isPending || scheme.isPending) return <p>Loading...</p>;
  if (!course || scheme.isError) {
    return (
      <div className="grid gap-2">
        <BackToCourses />
        <p role="alert">Could not load this course.</p>
      </div>
    );
  }
  const components = scheme.data.components;
  const set = components.length > 0;
  // Keyed, so a section keeps its state (a chosen file, say) when the order changes.
  const outline = <OutlineUpload key="outline" courseId={id} replace={set} />;
  const editor = (
    <SchemeEditor
      key={`scheme ${components.map((c) => c.id).join()}`}
      courseId={id}
      components={components}
    />
  );
  const materials = <MaterialsSection key="materials" courseId={id} />;
  const topics = <TopicsSection key="topics" courseId={id} />;
  const deadlines = <DeadlinesSection key="deadlines" courseId={id} />;
  // A new course starts from its outline. Once the scheme is set, deadlines and grades come first.
  const sections = set
    ? [
        deadlines,
        <Results key="results" courseId={id} components={components} />,
        <Projection key="need" course={course} components={components} />,
        materials,
        topics,
        editor,
        outline,
      ]
    : [outline, deadlines, editor, materials, topics];
  return (
    <div className="grid gap-6">
      <PageHeader
        back={<BackToCourses />}
        title={course.code}
        description={course.title}
        actions={
          <>
            <Link
              to="/courses/$id/notes"
              params={{ id }}
              search={{ topic: undefined }}
              className={cn(buttonVariants({ variant: "outline" }), TAP)}
            >
              <NotebookTextIcon aria-hidden="true" />
              Notes
            </Link>
            <ReviewLink courseId={id} />
          </>
        }
      />
      <CourseSummary course={course} components={components} />
      {sections}
    </div>
  );
}

function CourseSummary({
  course,
  components,
}: {
  course: CourseOut;
  components: ComponentOut[];
}) {
  const facts: [string, string][] = [
    ["Term", termLabel(course.term)],
    [
      "Credits",
      course.credits === null ? "Not set" : String(Number(course.credits)),
    ],
    ["Target", course.target_letter ?? "Not set"],
  ];
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-3 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10 sm:grid-cols-4">
      {facts.map(([term, value]) => (
        <div key={term} className="grid content-start gap-0.5">
          <dt className="text-muted-foreground">{term}</dt>
          <dd className="font-medium">{value}</dd>
        </div>
      ))}
      <div className="grid content-start gap-0.5">
        <dt className="text-muted-foreground">Grading scheme</dt>
        {components.length > 0 ? (
          <dd className="flex items-center gap-1.5 font-medium">
            <CircleCheckIcon className="size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            {plural(components.length, "component")}
          </dd>
        ) : (
          <dd className="flex items-center gap-1.5 font-medium text-amber-700 dark:text-amber-400">
            <CircleAlertIcon className="size-4 shrink-0" />
            Not set
          </dd>
        )}
      </div>
    </dl>
  );
}

function SchemeEditor({
  courseId,
  components,
}: {
  courseId: string;
  components: ComponentOut[];
}) {
  const refresh = useRefreshGrades();
  const [rows, setRows] = useState<Row[]>(() => toRows(components));
  const [serverErrors, setServerErrors] = useState<Record<string, string>>({});
  const [message, setMessage] = useState("");
  const save = useMutation(setGradingSchemeMutation());
  const gap = weightGap(rows);
  const invalid = rows.some((r) => rowError(r) !== null);

  const onSave = async () => {
    // Blank rows go, so a server error's row index matches the rows sent.
    const kept = rows.filter((r) => !isBlank(r));
    setRows(kept);
    setServerErrors({});
    setMessage("");
    try {
      await save.mutateAsync({
        path: { course_id: courseId },
        body: { components: toBody(kept) },
      });
      setMessage("Saved.");
      await refresh();
    } catch (error) {
      const problem = error as Problem;
      const byRow: Record<string, string> = {};
      for (const e of problem.errors ?? []) byRow[e.field] = e.message;
      setServerErrors(byRow);
      setMessage(
        byRow.components ??
          (Object.keys(byRow).length
            ? "Fix the rows marked below."
            : problemMessage(error, "Could not save the grading scheme.")),
      );
    }
  };

  return (
    <Section
      id="scheme"
      title="Grading scheme"
      description={
        components.length > 0
          ? "The parts of your grade. Weights that are not bonus add up to 100%."
          : "No outline? Enter the parts of your grade here. Weights that are not bonus add up to 100%."
      }
    >
      <SchemeRows rows={rows} setRows={setRows} serverErrors={serverErrors} />
      <p
        role="status"
        className={cn(
          "min-h-5",
          gap ? "text-destructive" : "text-muted-foreground",
        )}
      >
        {gap || message}
      </p>
      <div className="grid grid-cols-2 gap-2 sm:flex">
        <Button
          variant="outline"
          className={TAP}
          onClick={() => setRows([...rows, emptyRow()])}
        >
          <PlusIcon />
          Add component
        </Button>
        <Button
          className={TAP}
          disabled={Boolean(gap) || invalid || save.isPending}
          onClick={() => void onSave()}
        >
          Save scheme
        </Button>
      </div>
    </Section>
  );
}

function Results({
  courseId,
  components,
}: {
  courseId: string;
  components: ComponentOut[];
}) {
  const refresh = useRefreshGrades();
  const results = useQuery(
    listResultsOptions({ path: { course_id: courseId } }),
  );
  const record = useMutation(recordResultMutation());
  const remove = useMutation(deleteResultMutation());
  const [componentId, setComponentId] = useState(components[0].id);
  const [item, setItem] = useState("1");
  const [score, setScore] = useState("");
  const [max, setMax] = useState("100");
  const [error, setError] = useState("");
  const component =
    components.find((c) => c.id === componentId) ?? components[0];
  const byId = new Map(components.map((c) => [c.id, c]));

  const onRecord = async () => {
    const [s, m, n] = [Number(score), Number(max), Number(item)];
    if (!score.trim() || !(s >= 0) || !(m > 0)) {
      return setError("Enter a score of 0 or more out of a maximum above 0.");
    }
    if (s > m) return setError("The score can be at most the maximum.");
    if (!Number.isInteger(n) || n < 1 || n > component.item_count) {
      return setError(`Item is a number from 1 to ${component.item_count}.`);
    }
    setError("");
    try {
      await record.mutateAsync({
        path: { course_id: courseId },
        body: {
          component_id: component.id,
          item_index: n,
          score: score.trim(),
          max_score: max.trim(),
        },
      });
      setScore("");
      await refresh();
    } catch (e) {
      setError(problemMessage(e, "Could not record the result."));
    }
  };

  const onDelete = async (r: ResultOut) => {
    try {
      await remove.mutateAsync({ path: { result_id: r.id } });
      await refresh();
    } catch (e) {
      setError(problemMessage(e, "Could not delete the result."));
    }
  };

  return (
    <Section
      id="results"
      title="Results"
      description="Add a mark when you get it back. What you need updates below."
    >
      <div className="grid gap-3 sm:flex sm:flex-wrap sm:items-end">
        <div className="grid gap-1.5 sm:w-52">
          <Label htmlFor="result-component">Component</Label>
          <NativeSelect
            id="result-component"
            className={cn("w-full", TAP_SELECT)}
            value={component.id}
            onChange={(e) => setComponentId(e.target.value)}
          >
            {components.map((c) => (
              <NativeSelectOption key={c.id} value={c.id}>
                {c.name}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="flex gap-3">
          {component.item_count > 1 && (
            <div className="grid flex-1 gap-1.5 sm:w-20 sm:flex-none">
              <Label htmlFor="result-item">Item</Label>
              <Input
                id="result-item"
                inputMode="numeric"
                className={TAP}
                value={item}
                onChange={(e) => setItem(e.target.value)}
              />
            </div>
          )}
          <div className="grid flex-1 gap-1.5 sm:w-24 sm:flex-none">
            <Label htmlFor="result-score">Score</Label>
            <Input
              id="result-score"
              inputMode="decimal"
              className={TAP}
              value={score}
              onChange={(e) => setScore(e.target.value)}
            />
          </div>
          <div className="grid flex-1 gap-1.5 sm:w-24 sm:flex-none">
            <Label htmlFor="result-max">Out of</Label>
            <Input
              id="result-max"
              inputMode="decimal"
              className={TAP}
              value={max}
              onChange={(e) => setMax(e.target.value)}
            />
          </div>
        </div>
        <Button
          className={TAP}
          disabled={record.isPending}
          onClick={() => void onRecord()}
        >
          Record result
        </Button>
      </div>
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {results.data && results.data.length > 0 && (
        <ul className="divide-y border-t">
          {results.data.map((r) => {
            const c = byId.get(r.component_id);
            const pct = (Number(r.score) / Number(r.max_score)) * 100;
            return (
              <li key={r.id} className="flex items-center gap-3 py-2">
                <div className="min-w-0 flex-1">
                  <p className="font-medium wrap-break-word">
                    {c?.name}
                    {c && c.item_count > 1 && `, item ${r.item_index}`}
                  </p>
                  <p className="text-muted-foreground">
                    {Number(r.score)} / {Number(r.max_score)}
                  </p>
                </div>
                <span className="font-medium tabular-nums">
                  {pct.toFixed(1)}%
                </span>
                <Button
                  variant="ghost"
                  size="icon"
                  className={cn(TAP_ICON, "text-muted-foreground")}
                  aria-label={`Delete ${c?.name} item ${r.item_index}`}
                  title="Delete"
                  onClick={() => void onDelete(r)}
                >
                  <Trash2Icon />
                </Button>
              </li>
            );
          })}
        </ul>
      )}
    </Section>
  );
}

const STATUS: Record<LetterNeed["status"], string> = {
  secured: "Secured",
  reachable: "Reachable",
  not_reachable: "Not reachable",
};

const STATUS_COLOR: Record<LetterNeed["status"], string> = {
  secured: "text-emerald-700 dark:text-emerald-400",
  reachable: "",
  not_reachable: "text-destructive",
};

function Projection({
  course,
  components,
}: {
  course: CourseOut;
  components: ComponentOut[];
}) {
  const [target, setTarget] = useState(""); // "": the course's own target letter, if any
  const [assume, setAssume] = useState<Assumption>("current");
  const [custom, setCustom] = useState("80");
  const query = useQuery({
    ...getProjectionOptions({
      path: { course_id: course.id },
      query: {
        target: target || null,
        assume,
        assume_pct: assume === "custom" ? custom : null,
      },
    }),
    placeholderData: keepPreviousData, // no flicker while assumptions change
  });
  const p = query.data;
  const names = new Map(components.map((c) => [c.id, c.name]));
  const stats: [string, string, string?][] = p
    ? [
        [
          "Current average",
          p.current_average_pct === null
            ? "None yet"
            : `${p.current_average_pct}%`,
          `${p.graded_weight}% of the course graded`,
        ],
        [
          "Locked in",
          p.locked_in,
          Number(p.bonus) > 0 ? `plus ${p.bonus} bonus` : undefined,
        ],
        ["Still open", p.remaining_weight],
        ["Best possible", p.max_total],
      ]
    : [];
  return (
    <Section
      id="need"
      title="What do I need"
      description="Pick a target letter and how you expect to do on the rest."
      action={
        p?.cutoffs_assumed && (
          <Badge variant="outline">Cutoffs assumed: institution default</Badge>
        )
      }
    >
      {query.isError && (
        <p role="alert">{problemMessage(query.error, "Could not project.")}</p>
      )}
      {p && (
        <>
          <dl className="grid grid-cols-2 gap-x-4 gap-y-3 sm:grid-cols-4">
            {stats.map(([term, value, note]) => (
              <div key={term} className="grid content-start gap-0.5">
                <dt className="text-muted-foreground">{term}</dt>
                <dd className="text-lg font-semibold tabular-nums">{value}</dd>
                {note && (
                  <dd className="text-xs text-muted-foreground">{note}</dd>
                )}
              </div>
            ))}
          </dl>
          <div className="grid grid-cols-2 gap-3 sm:flex sm:flex-wrap sm:items-end">
            <div className="grid gap-1.5">
              <Label htmlFor="target">Target</Label>
              <NativeSelect
                id="target"
                className={cn("w-full sm:w-32", TAP_SELECT)}
                value={target || p.target?.letter || ""}
                onChange={(e) => setTarget(e.target.value)}
              >
                <NativeSelectOption value="" disabled>
                  Pick a letter
                </NativeSelectOption>
                {p.cutoffs.map((c) => (
                  <NativeSelectOption key={c.letter} value={c.letter}>
                    {c.letter}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="assume">Assume the rest at</Label>
              <NativeSelect
                id="assume"
                className={cn("w-full sm:w-52", TAP_SELECT)}
                value={assume}
                onChange={(e) => setAssume(e.target.value as Assumption)}
              >
                <NativeSelectOption value="current">
                  my current averages
                </NativeSelectOption>
                <NativeSelectOption value="perfect">100%</NativeSelectOption>
                <NativeSelectOption value="custom">
                  a custom %
                </NativeSelectOption>
              </NativeSelect>
            </div>
            {assume === "custom" && (
              <div className="grid gap-1.5 sm:w-24">
                <Label htmlFor="custom">Custom %</Label>
                <Input
                  id="custom"
                  inputMode="decimal"
                  className={TAP}
                  value={custom}
                  onChange={(e) => setCustom(e.target.value)}
                />
              </div>
            )}
          </div>
          {(p.projected_total !== null || p.target) && (
            <div className="grid gap-1.5 rounded-lg bg-muted p-3">
              {p.projected_total !== null && (
                <p>
                  At these assumptions you finish at {p.projected_total}
                  {p.projected_letter && ` (${p.projected_letter})`}.
                </p>
              )}
              {p.target && (
                <p className="font-medium">
                  {p.target.status === null
                    ? "Record a result first, or assume 100% or a custom average."
                    : p.target.status === "secured"
                      ? `${p.target.letter} is secured whatever you get on ${names.get(p.target.component_id)}.`
                      : `For ${p.target.letter} you need ${p.target.needed_pct}% on ${names.get(p.target.component_id)}${p.target.status === "not_reachable" ? ", which is not reachable" : ""}.`}
                  {p.target.formula && (
                    <span className="mt-1 block font-mono text-xs font-normal text-muted-foreground wrap-anywhere">
                      {p.target.formula}
                    </span>
                  )}
                </p>
              )}
            </div>
          )}
          <div className="grid gap-2">
            <h3 className="font-medium">Every letter</h3>
            <ul className="divide-y rounded-lg border">
              {p.letters.map((n) => (
                <li
                  key={n.letter}
                  className="grid grid-cols-[4.5rem_minmax(0,1fr)] gap-x-3 gap-y-0.5 px-3 py-2 sm:grid-cols-[5rem_10rem_minmax(0,1fr)] sm:items-baseline"
                >
                  <span className="font-medium">
                    {n.letter} ({Number(n.min_pct)}%)
                  </span>
                  <span className={STATUS_COLOR[n.status]}>
                    {STATUS[n.status]}
                    {n.status !== "secured" &&
                      n.needed_pct !== null &&
                      `: ${n.needed_pct}%`}
                  </span>
                  <span className="col-start-2 font-mono text-xs text-muted-foreground wrap-anywhere sm:col-start-auto">
                    {n.formula}
                  </span>
                </li>
              ))}
            </ul>
          </div>
        </>
      )}
    </Section>
  );
}
