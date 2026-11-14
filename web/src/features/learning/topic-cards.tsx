import { useId, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChevronRightIcon,
  LoaderCircleIcon,
  PauseIcon,
  PencilIcon,
  PlayIcon,
} from "lucide-react";
import {
  addCardMutation,
  deleteCardMutation,
  generateCardsMutation,
  getTopicCardsOptions,
  updateCardMutation,
} from "@studypilot/api-client/react-query";
import type {
  Citation,
  FlashcardOut,
  TopicCardsOut,
} from "@studypilot/api-client";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Markdown } from "@/components/markdown";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { ConfirmArchive } from "@/features/courses/confirm-archive";
import { TAP, TAP_ICON } from "@/features/courses/touch";
import { CitationDialog, SourceChip } from "@/features/materials/topic-notes";
import { problemMessage } from "@/lib/api";
import { fromNow } from "@/lib/time";
import { cn } from "@/lib/utils";
import { cardSources } from "./cards";

const FAILED: Record<string, string> = {
  budget_exhausted: "This month's AI budget for flashcards is spent.",
  model_unavailable: "The AI model did not answer. Try again in a moment.",
  invalid_output: "No card cited your materials, so none was kept.",
};

/** The server's limit for each side. */
const SIDE_MAX = 2000;

/** "Due now" or "Due in 3 days". A minute's slack covers clock skew with the server. */
function dueLabel(card: FlashcardOut, now: number) {
  return Date.parse(card.due_at) <= now + 60_000
    ? "Due now"
    : `Due ${fromNow(card.due_at, now)}`;
}

function CardForm({
  front: front0 = "",
  back: back0 = "",
  busy,
  onSave,
  onCancel,
}: {
  front?: string;
  back?: string;
  busy: boolean;
  onSave: (front: string, back: string) => void;
  onCancel: () => void;
}) {
  const id = useId();
  const [front, setFront] = useState(front0);
  const [back, setBack] = useState(back0);
  const ready = front.trim() !== "" && back.trim() !== "";
  return (
    <form
      className="grid gap-3 rounded-lg border p-3"
      onSubmit={(e) => {
        e.preventDefault();
        if (ready) onSave(front, back);
      }}
    >
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-front`}>Front</Label>
        <Textarea
          id={`${id}-front`}
          value={front}
          maxLength={SIDE_MAX}
          required
          placeholder="A question, or a sentence with ____ for the term"
          onChange={(e) => setFront(e.target.value)}
        />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor={`${id}-back`}>Back</Label>
        <Textarea
          id={`${id}-back`}
          value={back}
          maxLength={SIDE_MAX}
          required
          placeholder="The answer"
          onChange={(e) => setBack(e.target.value)}
        />
      </div>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" className={TAP} disabled={!ready || busy}>
          {busy ? "Saving..." : "Save card"}
        </Button>
        <Button
          type="button"
          variant="ghost"
          className={TAP}
          onClick={onCancel}
        >
          Cancel
        </Button>
      </div>
    </form>
  );
}

function CardItem({
  card,
  n,
  citations,
  now,
  busy,
  onEdit,
  onSuspend,
  onDelete,
  onCite,
}: {
  card: FlashcardOut;
  /** Its place in the list, which names its buttons. */
  n: number;
  citations: Citation[];
  now: number;
  busy: boolean;
  onEdit: () => void;
  onSuspend: () => void;
  onDelete: () => void;
  onCite: (c: Citation) => void;
}) {
  const name = `card ${n}`;
  return (
    <li className="grid gap-2 rounded-lg border p-3">
      <div
        className={cn("grid min-w-0 gap-1.5", card.suspended && "opacity-60")}
      >
        <div className="font-medium">
          <Markdown>{card.front_md}</Markdown>
        </div>
        <div className="text-muted-foreground">
          <Markdown>{card.back_md}</Markdown>
        </div>
      </div>
      {/* The buttons sit under the text, so a phone gives the text its full width. */}
      <div className="flex flex-wrap items-center justify-end gap-x-2 gap-y-1">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
          {card.suspended ? (
            <Badge variant="outline">Suspended</Badge>
          ) : (
            <>
              {card.state === "new" && <Badge variant="secondary">New</Badge>}
              <span>{dueLabel(card, now)}</span>
            </>
          )}
          {cardSources(card, citations).map((c) => (
            <SourceChip key={c.chunk_id} citation={c} onCite={onCite} />
          ))}
        </div>
        <div className="flex">
          <Button
            variant="ghost"
            size="icon"
            aria-label={`Edit ${name}`}
            title="Edit"
            className={cn(TAP_ICON, "text-muted-foreground")}
            onClick={onEdit}
          >
            <PencilIcon />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            aria-label={`${card.suspended ? "Resume" : "Suspend"} ${name}`}
            title={card.suspended ? "Resume reviews" : "Suspend reviews"}
            disabled={busy}
            className={cn(TAP_ICON, "text-muted-foreground")}
            onClick={onSuspend}
          >
            {card.suspended ? <PlayIcon /> : <PauseIcon />}
          </Button>
          <ConfirmArchive
            verb="Delete"
            name={name}
            disabled={busy}
            onConfirm={onDelete}
          >
            Its review history goes with it.
          </ConfirmArchive>
        </div>
      </div>
    </li>
  );
}

function Cards({
  topicId,
  data,
  now,
  asking,
  onAsk,
  onCite,
}: {
  topicId: string;
  data: TopicCardsOut;
  /** When `data` arrived: due times read against it. */
  now: number;
  /** A request still on its way to the server. */
  asking: boolean;
  onAsk: () => void;
  onCite: (c: Citation) => void;
}) {
  const queryClient = useQueryClient();
  const refresh = () =>
    Promise.all(
      ["getTopicCards", "getDueCards"].map((id) =>
        queryClient.invalidateQueries({ queryKey: [{ _id: id }] }),
      ),
    );
  const add = useMutation({ ...addCardMutation(), onSuccess: refresh });
  const update = useMutation({ ...updateCardMutation(), onSuccess: refresh });
  const remove = useMutation({ ...deleteCardMutation(), onSuccess: refresh });
  /** The card being edited, "new" for the add form, or null. */
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");
  const making = asking || data.request?.status === "making";
  const failed =
    !making && data.request?.status === "failed" ? data.request : null;
  const empty = data.cards.length === 0;

  const run = async (action: () => Promise<unknown>, fallback: string) => {
    setError("");
    try {
      await action();
      setEditing(null);
    } catch (err) {
      setError(problemMessage(err, fallback));
    }
  };
  const save = (card: FlashcardOut | null) => (front: string, back: string) =>
    void run(
      () =>
        card
          ? update.mutateAsync({
              path: { card_id: card.id },
              body: { front_md: front, back_md: back },
            })
          : add.mutateAsync({
              path: { topic_id: topicId },
              body: { front_md: front, back_md: back },
            }),
      "Could not save the card. Try again.",
    );

  return (
    <>
      {empty && !making && !failed && (
        <p className="text-muted-foreground">
          Flashcards on this topic, made from your materials, with the source of
          each card. You review them on the Review page.
        </p>
      )}
      {making && (
        <p
          role="status"
          className="flex items-center gap-2 text-muted-foreground"
        >
          <LoaderCircleIcon
            aria-hidden="true"
            className="size-4 animate-spin"
          />
          Making cards. This can take a minute.
        </p>
      )}
      {failed && (
        <Alert variant="destructive">
          <AlertTitle>Could not make cards</AlertTitle>
          <AlertDescription>
            {FAILED[failed.error_code ?? ""] ?? "Something went wrong."}
          </AlertDescription>
          <div className="col-start-2 mt-2">
            <Button
              variant="outline"
              size="sm"
              className="text-foreground"
              onClick={onAsk}
            >
              Try again
            </Button>
          </div>
        </Alert>
      )}
      {!empty && (
        <ul aria-label="Flashcards" className="grid gap-2">
          {data.cards.map((card, i) =>
            editing === card.id ? (
              <li key={card.id}>
                <CardForm
                  front={card.front_md}
                  back={card.back_md}
                  busy={update.isPending}
                  onSave={save(card)}
                  onCancel={() => setEditing(null)}
                />
              </li>
            ) : (
              <CardItem
                key={card.id}
                card={card}
                n={i + 1}
                citations={data.citations}
                now={now}
                busy={update.isPending || remove.isPending}
                onEdit={() => setEditing(card.id)}
                onSuspend={() =>
                  void run(
                    () =>
                      update.mutateAsync({
                        path: { card_id: card.id },
                        body: { suspended: !card.suspended },
                      }),
                    "Could not change the card. Try again.",
                  )
                }
                onDelete={() =>
                  void run(
                    () => remove.mutateAsync({ path: { card_id: card.id } }),
                    "Could not delete the card. Try again.",
                  )
                }
                onCite={onCite}
              />
            ),
          )}
        </ul>
      )}
      {editing === "new" && (
        <CardForm
          busy={add.isPending}
          onSave={save(null)}
          onCancel={() => setEditing(null)}
        />
      )}
      {error && (
        <p role="alert" className="text-destructive">
          {error}
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {!making && (
          <Button
            variant={empty ? "default" : "outline"}
            className={TAP}
            onClick={onAsk}
          >
            {empty ? "Make cards" : "Make more"}
          </Button>
        )}
        {editing !== "new" && (
          <Button
            variant="ghost"
            className={TAP}
            onClick={() => setEditing("new")}
          >
            Write a card
          </Button>
        )}
      </div>
    </>
  );
}

/** A topic's flashcards, folded away until opened. Each card cites the passages it came from. */
export function TopicCards({ topicId }: { topicId: string }) {
  const [open, setOpen] = useState(false);
  const [cited, setCited] = useState<Citation | null>(null);
  const options = getTopicCardsOptions({ path: { topic_id: topicId } });
  const cards = useQuery({
    ...options,
    enabled: open,
    // SSE CardsCreated and CardsFailed refresh it too; this covers a dropped stream.
    refetchInterval: (q) =>
      q.state.data?.request?.status === "making" ? 5000 : false,
  });
  const queryClient = useQueryClient();
  const make = useMutation({
    ...generateCardsMutation(),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: options.queryKey }),
  });
  return (
    <details
      className="group min-w-0"
      onToggle={(e) => setOpen(e.currentTarget.open)}
    >
      <summary className="flex min-h-10 w-fit cursor-pointer items-center gap-1 rounded-md font-medium outline-none focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8">
        <ChevronRightIcon
          aria-hidden="true"
          className="size-4 transition-transform group-open:rotate-90"
        />
        Flashcards
      </summary>
      <div className="flex flex-col gap-3 pt-2">
        {cards.isPending ? (
          <LoadingSkeleton rows={2} label="Loading flashcards" />
        ) : cards.isError ? (
          <InlineError
            title="Could not load the flashcards"
            error={cards.error}
            onRetry={() => cards.refetch()}
          />
        ) : (
          <Cards
            topicId={topicId}
            data={cards.data}
            now={cards.dataUpdatedAt}
            asking={make.isPending}
            onAsk={() => make.mutate({ path: { topic_id: topicId } })}
            onCite={setCited}
          />
        )}
        {make.isError && (
          <InlineError title="Could not ask for cards" error={make.error} />
        )}
      </div>
      <CitationDialog citation={cited} onClose={() => setCited(null)} />
    </details>
  );
}
