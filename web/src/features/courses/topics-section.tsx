import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import {
  ListTreeIcon,
  LoaderCircleIcon,
  NotebookTextIcon,
  PencilIcon,
  PlusIcon,
  SparklesIcon,
} from "lucide-react";
import {
  createTopicsMutation,
  deleteTopicMutation,
  getTopicCoverageOptions,
  listTopicsOptions,
  suggestTopicsMutation,
  updateTopicMutation,
} from "@studypilot/api-client/react-query";
import type {
  ProposedTopic,
  TopicCoverageOut,
  TopicIn,
  TopicOut,
  UntaggedChunk,
} from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { FormField } from "@/components/form-field";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { problemMessage, type Problem } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TopicCards } from "@/features/learning/topic-cards";
import { ConfirmArchive } from "./confirm-archive";
import { plural } from "./format";
import { Section } from "./section";
import { CHECK_CARD, CHECKBOX, TAP, TAP_ICON } from "./touch";

type Draft = {
  name: string;
  week: string;
  description: string;
  objectives: string;
};

const draft = (t?: TopicOut): Draft => ({
  name: t?.name ?? "",
  week: t?.week == null ? "" : String(t.week),
  description: t?.description ?? "",
  objectives: t?.objectives.join("\n") ?? "",
});

/** The form as the API takes it: a blank week or description is null, one objective a line. */
const topicIn = (d: Draft): Required<TopicIn> => ({
  name: d.name.trim(),
  week: d.week.trim() ? Number(d.week) : null,
  description: d.description.trim() || null,
  objectives: d.objectives
    .split("\n")
    .map((o) => o.trim())
    .filter(Boolean),
});

const capitalize = (s: string) => s[0].toUpperCase() + s.slice(1);

/** Add or edit one topic. A 422 lands on its field (`name`, or `topics.0.name` on create). */
function TopicForm({
  topic,
  onSave,
  onCancel,
}: {
  topic?: TopicOut;
  onSave: (body: Required<TopicIn>) => Promise<unknown>;
  onCancel: () => void;
}) {
  const [d, setD] = useState(() => draft(topic));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [saving, setSaving] = useState(false);
  const id = `topic-${topic?.id ?? "new"}`;
  const set =
    (field: keyof Draft) =>
    (e: React.ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) =>
      setD({ ...d, [field]: e.target.value });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setErrors({});
    try {
      await onSave(topicIn(d));
    } catch (err) {
      const byField: Record<string, string> = {};
      for (const fe of (err as Problem).errors ?? []) {
        const field = fe.field.replace(/^topics\.\d+\./, "").split(".")[0];
        byField[field] = capitalize(fe.message);
      }
      setErrors(
        Object.keys(byField).length > 0
          ? byField
          : {
              form: problemMessage(err, "Could not save the topic. Try again."),
            },
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <form
      aria-label={topic ? `Edit ${topic.name}` : "New topic"}
      onSubmit={(e) => void submit(e)}
      className="grid gap-3 rounded-lg border p-3"
    >
      <div className="grid gap-3 sm:grid-cols-[minmax(0,1fr)_8rem]">
        <FormField id={`${id}-name`} label="Name" error={errors.name}>
          {(control) => (
            <Input
              {...control}
              className={TAP}
              required
              maxLength={200}
              autoFocus
              value={d.name}
              onChange={set("name")}
            />
          )}
        </FormField>
        <FormField
          id={`${id}-week`}
          label="Week (optional)"
          error={errors.week}
        >
          {(control) => (
            <Input
              {...control}
              className={TAP}
              type="number"
              inputMode="numeric"
              min={1}
              max={30}
              value={d.week}
              onChange={set("week")}
            />
          )}
        </FormField>
      </div>
      <FormField
        id={`${id}-description`}
        label="Description (optional)"
        error={errors.description}
      >
        {(control) => (
          <Textarea
            {...control}
            maxLength={1000}
            value={d.description}
            onChange={set("description")}
          />
        )}
      </FormField>
      <FormField
        id={`${id}-objectives`}
        label="Learning objectives"
        hint="One per line."
        error={errors.objectives}
      >
        {(control) => (
          <Textarea
            {...control}
            value={d.objectives}
            onChange={set("objectives")}
          />
        )}
      </FormField>
      {errors.form && (
        <p role="alert" className="text-destructive">
          {errors.form}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" className={TAP} disabled={saving}>
          {saving ? "Saving..." : "Save"}
        </Button>
        <Button
          type="button"
          variant="outline"
          className={TAP}
          onClick={onCancel}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

function TopicRow({
  topic,
  chunks,
  deleting,
  onEdit,
  onDelete,
}: {
  topic: TopicOut;
  /** Passages tagged with it, or undefined while coverage loads. */
  chunks: number | undefined;
  deleting: boolean;
  onEdit: () => void;
  onDelete: () => void;
}) {
  const meta = [
    topic.week != null && `Week ${topic.week}`,
    chunks && plural(chunks, "passage"),
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="grid gap-2 rounded-lg border p-3">
      <div className="flex items-start gap-1">
        <div className="grid min-w-0 flex-1 gap-1">
          <p className="font-medium wrap-break-word">{topic.name}</p>
          {(meta || chunks === 0) && (
            <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-muted-foreground">
              {meta && <span>{meta}</span>}
              {chunks === 0 && <Badge variant="outline">No material yet</Badge>}
            </p>
          )}
        </div>
        <Button
          variant="ghost"
          size="icon"
          aria-label={`Edit ${topic.name}`}
          title="Edit"
          className={cn(TAP_ICON, "text-muted-foreground")}
          onClick={onEdit}
        >
          <PencilIcon />
        </Button>
        <ConfirmArchive
          verb="Delete"
          name={topic.name}
          disabled={deleting}
          onConfirm={onDelete}
        >
          Its learning objectives and the tags on your materials go with it. The
          materials stay.
        </ConfirmArchive>
      </div>
      {topic.description && (
        <p className="text-muted-foreground wrap-break-word">
          {topic.description}
        </p>
      )}
      {topic.objectives.length > 0 && (
        <ul
          aria-label="Learning objectives"
          className="grid list-disc gap-1 pl-5"
        >
          {topic.objectives.map((o, i) => (
            <li key={i} className="wrap-break-word">
              {o}
            </li>
          ))}
        </ul>
      )}
      <Link
        to="/courses/$id/notes"
        params={{ id: topic.course_id }}
        search={{ topic: topic.id }}
        className="flex min-h-10 w-fit items-center gap-1.5 rounded-md font-medium outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8"
      >
        <NotebookTextIcon aria-hidden="true" className="size-4" />
        Notes
      </Link>
      {chunks ? <TopicCards topicId={topic.id} /> : null}
    </li>
  );
}

/** Keep or drop each suggestion, then add the kept ones in one call. */
function Suggestions({
  topics,
  onAdd,
  onDiscard,
}: {
  topics: ProposedTopic[];
  onAdd: (kept: ProposedTopic[]) => Promise<unknown>;
  onDiscard: () => void;
}) {
  const [kept, setKept] = useState(() => topics.map(() => true));
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const chosen = topics.filter((_, i) => kept[i]);

  const add = async () => {
    setSaving(true);
    setError("");
    try {
      await onAdd(chosen);
    } catch (err) {
      // A 422 names its row: `topics.2.name`.
      const fe = (err as Problem).errors?.[0];
      const row = fe && /^topics\.(\d+)\./.exec(fe.field);
      const name = row ? chosen[Number(row[1])]?.name : undefined;
      setError(
        name && fe
          ? `${name}: ${fe.message}`
          : problemMessage(err, "Could not add the topics. Try again."),
      );
    } finally {
      setSaving(false);
    }
  };

  return (
    <div
      role="group"
      aria-labelledby="topic-suggestions"
      className="grid gap-3 rounded-lg border border-primary/30 p-3"
    >
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 id="topic-suggestions" className="font-medium">
          Suggested from your materials&apos; headings
        </h3>
        <span className="text-muted-foreground tabular-nums">
          {chosen.length} of {topics.length} kept
        </span>
      </div>
      <ul className="grid gap-2 sm:grid-cols-2">
        {topics.map((t, i) => (
          <li key={i} className="grid">
            <label className={CHECK_CARD}>
              <input
                type="checkbox"
                className={CHECKBOX}
                checked={kept[i]}
                onChange={(e) =>
                  setKept(kept.map((v, j) => (j === i ? e.target.checked : v)))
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
                {t.description && (
                  <span className="text-muted-foreground">{t.description}</span>
                )}
              </span>
            </label>
          </li>
        ))}
      </ul>
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        <Button
          className={TAP}
          disabled={chosen.length === 0 || saving}
          onClick={() => void add()}
        >
          {saving ? "Adding..." : `Add ${plural(chosen.length, "topic")}`}
        </Button>
        <Button variant="outline" className={TAP} onClick={onDiscard}>
          Discard
        </Button>
      </div>
    </div>
  );
}

const where = (c: UntaggedChunk) =>
  [
    c.material_title,
    c.page_no != null && `page ${c.page_no}`,
    c.slide_no != null && `slide ${c.slide_no}`,
  ]
    .filter(Boolean)
    .join(", ");

/** The heading path, minus a last heading the preview already starts with. */
const context = (c: UntaggedChunk) => {
  const last = c.heading_path.at(-1);
  const path =
    last && c.preview.startsWith(last)
      ? c.heading_path.slice(0, -1)
      : c.heading_path;
  return path.join(" › ");
};

/** The material's file, at the passage's page when it has one (PDF viewers read `#page=`). */
const fileHref = (c: UntaggedChunk) =>
  `/api/materials/${c.material_id}/file${c.page_no != null ? `#page=${c.page_no}` : ""}`;

/** The passages no topic covers, folded away: logistics often belong here. */
function Untagged({ coverage }: { coverage: TopicCoverageOut }) {
  const total = coverage.chunk_count - coverage.tagged_count;
  if (total === 0) return null;
  return (
    <details>
      <summary className="flex min-h-10 w-fit cursor-pointer items-center rounded-md font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8">
        Untagged passages ({total})
      </summary>
      <div className="grid gap-2 pt-2">
        <p className="text-muted-foreground">
          No topic covers {plural(total, "passage")}. Logistics such as office
          hours often fit none. A lecture passage here may need a new topic.
          {total > coverage.untagged.length &&
            ` The first ${coverage.untagged.length} are listed.`}
        </p>
        <ul className="grid gap-2">
          {coverage.untagged.map((c) => {
            const path = context(c);
            return (
              <li key={c.id} className="grid gap-0.5 rounded-lg border p-3">
                <a
                  href={fileHref(c)}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="w-fit rounded-sm font-medium wrap-anywhere underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  {where(c)}
                  <span className="sr-only"> (opens in a new tab)</span>
                </a>
                {path && (
                  <p className="text-xs text-muted-foreground wrap-break-word">
                    {path}
                  </p>
                )}
                <p className="line-clamp-2 text-muted-foreground wrap-break-word">
                  {c.preview}
                </p>
              </li>
            );
          })}
        </ul>
      </div>
    </details>
  );
}

/** On the course page: the topics, the material behind each, and what no topic covers. */
export function TopicsSection({ courseId }: { courseId: string }) {
  const queryClient = useQueryClient();
  const path = { path: { course_id: courseId } };
  const topics = useQuery(listTopicsOptions(path));
  const coverage = useQuery(getTopicCoverageOptions(path));
  const create = useMutation(createTopicsMutation());
  const update = useMutation(updateTopicMutation());
  const remove = useMutation(deleteTopicMutation());
  const suggest = useMutation(suggestTopicsMutation());
  /** The topic being edited, "new" for the add form, or null. */
  const [editing, setEditing] = useState<string | null>(null);
  const [suggested, setSuggested] = useState<ProposedTopic[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  // ponytail: a PATCH without a rename emits no event, so every change refetches both.
  const refresh = () =>
    Promise.all(
      ["listTopics", "getTopicCoverage"].map((id) =>
        queryClient.invalidateQueries({ queryKey: [{ _id: id }] }),
      ),
    );
  const say = (message: string) => {
    setError("");
    setNotice(message);
  };

  const counts = coverage.data
    ? new Map(coverage.data.topics.map((t) => [t.topic_id, t.chunk_count]))
    : undefined;
  const hasMaterial = Boolean(coverage.data?.chunk_count);

  const onSuggest = async () => {
    say("");
    try {
      const { topics: found } = await suggest.mutateAsync(path);
      setSuggested(found.length > 0 ? found : null);
      if (found.length === 0) say("No new topics found in your materials.");
    } catch (err) {
      setError(problemMessage(err, "Could not suggest topics. Try again."));
    }
  };

  const addKept = async (kept: ProposedTopic[]) => {
    await create.mutateAsync({
      ...path,
      body: { topics: kept, source: "headings" },
    });
    setSuggested(null);
    say(`Added ${plural(kept.length, "topic")}.`);
    await refresh();
  };

  const onDelete = async (t: TopicOut) => {
    say("");
    try {
      await remove.mutateAsync({ path: { topic_id: t.id } });
      say(`Deleted ${t.name}.`);
      await refresh();
    } catch (err) {
      setError(problemMessage(err, `Could not delete ${t.name}. Try again.`));
    }
  };

  const actions = (
    <div className="flex flex-wrap gap-2">
      {hasMaterial && (
        <Button
          variant="outline"
          className={TAP}
          disabled={suggest.isPending}
          onClick={() => void onSuggest()}
        >
          {suggest.isPending ? (
            <LoaderCircleIcon className="animate-spin" />
          ) : (
            <SparklesIcon />
          )}
          {suggest.isPending ? "Suggesting..." : "Suggest topics"}
        </Button>
      )}
      <Button
        className={TAP}
        disabled={editing === "new"}
        onClick={() => {
          say("");
          setEditing("new");
        }}
      >
        <PlusIcon />
        Add topic
      </Button>
    </div>
  );

  const list = topics.data ?? [];
  return (
    <Section
      id="topics"
      title="Topics"
      description={
        coverage.data && hasMaterial
          ? `What the course covers. Tagged: ${coverage.data.tagged_count} of ${plural(coverage.data.chunk_count, "passage")} in your materials.`
          : "What the course covers. Your materials are tagged with these topics."
      }
      action={actions}
    >
      {notice && (
        <p role="status" className="text-muted-foreground">
          {notice}
        </p>
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      {suggested && (
        <Suggestions
          key={suggest.submittedAt}
          topics={suggested}
          onAdd={addKept}
          onDiscard={() => setSuggested(null)}
        />
      )}
      {editing === "new" && (
        <TopicForm
          onCancel={() => setEditing(null)}
          onSave={async (body) => {
            await create.mutateAsync({ ...path, body: { topics: [body] } });
            setEditing(null);
            say(`Added ${body.name}.`);
            await refresh();
          }}
        />
      )}
      {topics.isPending ? (
        <LoadingSkeleton rows={3} label="Loading topics" />
      ) : topics.isError ? (
        <InlineError
          title="Could not load the topics"
          error={topics.error}
          onRetry={() => topics.refetch()}
        />
      ) : list.length === 0 ? (
        editing !== "new" && (
          <EmptyState
            icon={ListTreeIcon}
            title="No topics yet"
            description={
              hasMaterial
                ? "Add them by hand, or suggest them from your materials' headings."
                : "Confirm an outline, or add them by hand. Once materials are read, they can be suggested from their headings."
            }
          />
        )
      ) : (
        <ol className="grid gap-2">
          {list.map((t) =>
            editing === t.id ? (
              <li key={t.id}>
                <TopicForm
                  topic={t}
                  onCancel={() => setEditing(null)}
                  onSave={async (body) => {
                    await update.mutateAsync({
                      path: { topic_id: t.id },
                      body,
                    });
                    setEditing(null);
                    say(`Saved ${body.name}.`);
                    await refresh();
                  }}
                />
              </li>
            ) : (
              <TopicRow
                key={t.id}
                topic={t}
                chunks={counts && (counts.get(t.id) ?? 0)}
                deleting={remove.isPending}
                onEdit={() => {
                  say("");
                  setEditing(t.id);
                }}
                onDelete={() => void onDelete(t)}
              />
            ),
          )}
        </ol>
      )}
      {coverage.isError && (
        <InlineError
          title="Could not load which material covers each topic"
          error={coverage.error}
          onRetry={() => coverage.refetch()}
        />
      )}
      {coverage.data && <Untagged coverage={coverage.data} />}
    </Section>
  );
}
