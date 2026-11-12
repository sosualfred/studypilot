import { useState } from "react";
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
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
  ComponentKind,
  ComponentOut,
  CourseOut,
  LetterNeed,
  ResultOut,
} from "@studypilot/api-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage, type Problem } from "@/lib/api";
import {
  KINDS,
  emptyRow,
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

export function GradingPage({ id }: { id: string }) {
  const courses = useQuery(listCoursesOptions());
  const scheme = useQuery(getGradingSchemeOptions({ path: { course_id: id } }));
  const course = courses.data?.find((c) => c.id === id);
  if (courses.isPending || scheme.isPending) return <p>Loading...</p>;
  if (!course || scheme.isError)
    return <p role="alert">Could not load this course.</p>;
  const components = scheme.data.components;
  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">
        {course.code}
        {course.title && ` ${course.title}`}
      </h1>
      <SchemeEditor
        key={components.map((c) => c.id).join()}
        courseId={id}
        components={components}
      />
      {components.length > 0 && (
        <>
          <Results courseId={id} components={components} />
          <Projection course={course} components={components} />
        </>
      )}
    </>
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

  const update = (i: number, change: Partial<Row>) =>
    setRows(rows.map((r, j) => (j === i ? { ...r, ...change } : r)));

  const onSave = async () => {
    setServerErrors({});
    setMessage("");
    try {
      await save.mutateAsync({
        path: { course_id: courseId },
        body: { components: toBody(rows) },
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
    <section aria-labelledby="scheme" className="mb-8">
      <h2 id="scheme" className="mb-2 font-medium">
        Grading scheme
      </h2>
      <div className="grid gap-3">
        {rows.map((row, i) => {
          const error =
            rowError(row) ??
            Object.entries(serverErrors).find(([f]) =>
              f.startsWith(`components.${i}.`),
            )?.[1];
          const n = i + 1;
          return (
            <fieldset key={i} className="rounded-lg border p-3">
              <legend className="sr-only">Component {n}</legend>
              <div className="flex flex-wrap items-end gap-2">
                <div className="grid gap-1">
                  <Label htmlFor={`name-${i}`}>Name</Label>
                  <Input
                    id={`name-${i}`}
                    value={row.name}
                    onChange={(e) => update(i, { name: e.target.value })}
                  />
                </div>
                <div className="grid gap-1">
                  <Label htmlFor={`kind-${i}`}>Kind</Label>
                  <NativeSelect
                    id={`kind-${i}`}
                    value={row.kind}
                    onChange={(e) =>
                      update(i, { kind: e.target.value as ComponentKind })
                    }
                  >
                    {KINDS.map((k) => (
                      <NativeSelectOption key={k} value={k}>
                        {k}
                      </NativeSelectOption>
                    ))}
                  </NativeSelect>
                </div>
                <div className="grid w-24 gap-1">
                  <Label htmlFor={`weight-${i}`}>Weight %</Label>
                  <Input
                    id={`weight-${i}`}
                    inputMode="decimal"
                    value={row.weight}
                    onChange={(e) => update(i, { weight: e.target.value })}
                  />
                </div>
                <div className="grid w-20 gap-1">
                  <Label htmlFor={`items-${i}`}>Items</Label>
                  <Input
                    id={`items-${i}`}
                    inputMode="numeric"
                    value={row.items}
                    onChange={(e) => update(i, { items: e.target.value })}
                  />
                </div>
                <div className="grid w-24 gap-1">
                  <Label htmlFor={`drop-${i}`}>Drop lowest</Label>
                  <Input
                    id={`drop-${i}`}
                    inputMode="numeric"
                    value={row.drop}
                    onChange={(e) => update(i, { drop: e.target.value })}
                  />
                </div>
                <label className="flex items-center gap-2 pb-2 text-sm">
                  <input
                    type="checkbox"
                    checked={row.bonus}
                    onChange={(e) => update(i, { bonus: e.target.checked })}
                  />
                  Bonus
                </label>
                <Button
                  variant="outline"
                  size="sm"
                  aria-label={`Remove component ${n}`}
                  onClick={() => setRows(rows.filter((_, j) => j !== i))}
                >
                  Remove
                </Button>
              </div>
              {error && (
                <p className="mt-2 text-sm text-destructive">{error}</p>
              )}
            </fieldset>
          );
        })}
      </div>
      <div className="mt-3 flex flex-wrap items-center gap-3">
        <Button
          variant="outline"
          onClick={() => setRows([...rows, emptyRow()])}
        >
          Add component
        </Button>
        <Button
          disabled={Boolean(gap) || invalid || save.isPending}
          onClick={() => void onSave()}
        >
          Save scheme
        </Button>
        <span
          role="status"
          className={gap ? "text-sm text-destructive" : "text-sm"}
        >
          {gap || message}
        </span>
      </div>
    </section>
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
  const names = new Map(components.map((c) => [c.id, c.name]));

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
    <section aria-labelledby="results" className="mb-8">
      <h2 id="results" className="mb-2 font-medium">
        Results
      </h2>
      <div className="flex flex-wrap items-end gap-2">
        <div className="grid gap-1">
          <Label htmlFor="result-component">Component</Label>
          <NativeSelect
            id="result-component"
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
        {component.item_count > 1 && (
          <div className="grid w-20 gap-1">
            <Label htmlFor="result-item">Item</Label>
            <Input
              id="result-item"
              inputMode="numeric"
              value={item}
              onChange={(e) => setItem(e.target.value)}
            />
          </div>
        )}
        <div className="grid w-24 gap-1">
          <Label htmlFor="result-score">Score</Label>
          <Input
            id="result-score"
            inputMode="decimal"
            value={score}
            onChange={(e) => setScore(e.target.value)}
          />
        </div>
        <div className="grid w-24 gap-1">
          <Label htmlFor="result-max">Out of</Label>
          <Input
            id="result-max"
            inputMode="decimal"
            value={max}
            onChange={(e) => setMax(e.target.value)}
          />
        </div>
        <Button disabled={record.isPending} onClick={() => void onRecord()}>
          Record result
        </Button>
      </div>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {results.data && results.data.length > 0 && (
        <ul className="mt-3 grid gap-1">
          {results.data.map((r) => (
            <li key={r.id} className="flex items-center gap-3 text-sm">
              <span className="mr-auto">
                {names.get(r.component_id)} item {r.item_index}:{" "}
                {Number(r.score)} / {Number(r.max_score)} (
                {((Number(r.score) / Number(r.max_score)) * 100).toFixed(1)}%)
              </span>
              <Button
                variant="outline"
                size="sm"
                aria-label={`Delete ${names.get(r.component_id)} item ${r.item_index}`}
                onClick={() => void onDelete(r)}
              >
                Delete
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const STATUS: Record<LetterNeed["status"], string> = {
  secured: "Secured",
  reachable: "Reachable",
  not_reachable: "Not reachable",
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
  return (
    <section aria-labelledby="need" className="mb-8">
      <h2 id="need" className="mb-2 font-medium">
        What do I need
      </h2>
      {query.isError && (
        <p role="alert">{problemMessage(query.error, "Could not project.")}</p>
      )}
      {p && (
        <>
          <p className="mb-2 text-sm">
            {p.current_average_pct === null
              ? "Nothing graded yet."
              : `Current average ${p.current_average_pct}% on ${p.graded_weight}% of the course graded.`}{" "}
            Locked in {p.locked_in}
            {Number(p.bonus) > 0 && ` plus ${p.bonus} bonus`},{" "}
            {p.remaining_weight} still open, best possible {p.max_total}.
          </p>
          {p.projected_total !== null && (
            <p className="mb-2 text-sm">
              At these assumptions you finish at {p.projected_total}
              {p.projected_letter && ` (${p.projected_letter})`}.
            </p>
          )}
          {p.cutoffs_assumed && (
            <Badge variant="outline" className="mb-2">
              Cutoffs assumed: institution default
            </Badge>
          )}
          <table className="mb-4 w-full text-sm">
            <thead>
              <tr className="text-left">
                <th className="py-1">Letter</th>
                <th>Needs on the rest</th>
                <th>How</th>
              </tr>
            </thead>
            <tbody>
              {p.letters.map((n) => (
                <tr key={n.letter} className="border-t">
                  <td className="py-1">
                    {n.letter} ({Number(n.min_pct)}%)
                  </td>
                  <td>
                    {STATUS[n.status]}
                    {n.status !== "secured" &&
                      n.needed_pct !== null &&
                      `: ${n.needed_pct}%`}
                  </td>
                  <td className="font-mono text-xs">{n.formula}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="flex flex-wrap items-end gap-2">
            <div className="grid gap-1">
              <Label htmlFor="target">Target</Label>
              <NativeSelect
                id="target"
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
            <div className="grid gap-1">
              <Label htmlFor="assume">Assume the rest at</Label>
              <NativeSelect
                id="assume"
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
              <div className="grid w-24 gap-1">
                <Label htmlFor="custom">Custom %</Label>
                <Input
                  id="custom"
                  inputMode="decimal"
                  value={custom}
                  onChange={(e) => setCustom(e.target.value)}
                />
              </div>
            )}
          </div>
          {p.target && (
            <p className="mt-3 text-sm">
              {p.target.status === null
                ? "Record a result first, or assume 100% or a custom average."
                : p.target.status === "secured"
                  ? `${p.target.letter} is secured whatever you get on ${names.get(p.target.component_id)}.`
                  : `For ${p.target.letter} you need ${p.target.needed_pct}% on ${names.get(p.target.component_id)}${p.target.status === "not_reachable" ? ", which is not reachable" : ""}.`}
              {p.target.formula && (
                <span className="ml-2 font-mono text-xs">
                  {p.target.formula}
                </span>
              )}
            </p>
          )}
        </>
      )}
    </section>
  );
}
