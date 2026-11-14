import { useCallback, useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { CircleCheckIcon, LayersIcon } from "lucide-react";
import { toast } from "sonner";
import {
  getDueCardsOptions,
  listCoursesOptions,
  reviewCardMutation,
} from "@studypilot/api-client/react-query";
import type { Citation, DueCardsOut } from "@studypilot/api-client";
import { EmptyState } from "@/components/empty-state";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Markdown } from "@/components/markdown";
import { PageHeader } from "@/components/page-header";
import { Button, buttonVariants } from "@/components/ui/button";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { plural } from "@/features/courses/format";
import { TAP, TAP_SELECT } from "@/features/courses/touch";
import { CitationDialog, SourceChip } from "@/features/materials/topic-notes";
import { fromNow } from "@/lib/time";
import { cn } from "@/lib/utils";
import { cardSources } from "./cards";

const RATINGS = [
  { rating: 1, label: "Again" },
  { rating: 2, label: "Hard" },
  { rating: 3, label: "Good" },
  { rating: 4, label: "Easy" },
] as const;

/** Cards fetched per round. */
const ROUND = 50;
/** A review's time from front to rating, capped so a card left open does not skew it. */
const MAX_REVIEW_MS = 10 * 60_000;
/** When the next card falls due within this, the page checks again by itself. */
const SOON_MS = 60 * 60_000;

/** "Review 3 cards" for a course page, while any of its cards are due. */
export function ReviewLink({ courseId }: { courseId: string }) {
  const due = useQuery(
    getDueCardsOptions({ query: { course_id: courseId, limit: 0 } }),
  );
  const n = due.data?.due_count ?? 0;
  if (n === 0) return null;
  return (
    <Link
      to="/review"
      search={{ course: courseId }}
      className={cn(buttonVariants({ variant: "outline" }), TAP)}
    >
      <LayersIcon aria-hidden="true" />
      Review {plural(n, "card")}
    </Link>
  );
}

function CaughtUp({
  data,
  reviewed,
  onAgain,
}: {
  data: DueCardsOut;
  reviewed: number;
  onAgain: () => void;
}) {
  const [now] = useState(Date.now);
  const next = data.next_due_at;
  useEffect(() => {
    if (!next) return;
    const wait = Date.parse(next) - Date.now();
    if (wait > SOON_MS) return;
    const timer = setTimeout(onAgain, Math.max(wait, 0) + 1000);
    return () => clearTimeout(timer);
  }, [next, onAgain]);
  return (
    <EmptyState
      icon={CircleCheckIcon}
      title={
        reviewed
          ? `All caught up. You reviewed ${plural(reviewed, "card")}.`
          : "All caught up"
      }
      description={
        next
          ? `The next card is due ${fromNow(next, now)}.`
          : "No cards to review. Make cards from a topic on its course page."
      }
      action={
        !next && (
          <Link
            to="/courses"
            className={cn(buttonVariants({ variant: "outline" }), TAP)}
          >
            Courses
          </Link>
        )
      }
    />
  );
}

/**
 * One pass over the due cards as fetched when it began: refetches meanwhile (SSE, focus) leave
 * its queue alone. Two taps a card: Show answer, then a rating.
 */
function Session({
  data,
  codes,
  reviewed,
  onDone,
}: {
  data: DueCardsOut;
  codes: Map<string, string>;
  reviewed: number;
  /** The queue is done: its reviews still on their way, and how many there were. */
  onDone: (pending: Promise<unknown>[], count: number) => void;
}) {
  const [{ cards, citations }] = useState(data);
  const [index, setIndex] = useState(0);
  const [shown, setShown] = useState(false);
  const [cited, setCited] = useState<Citation | null>(null);
  const frontShownAt = useRef(0);
  const pending = useRef<Promise<unknown>[]>([]);
  const review = useMutation(reviewCardMutation());
  const card = cards.at(index);

  useEffect(() => {
    frontShownAt.current = performance.now();
  }, [index]);

  const rate = (rating: number) => {
    if (!card) return;
    const spent = Math.round(performance.now() - frontShownAt.current);
    pending.current.push(
      review
        .mutateAsync({
          path: { card_id: card.id },
          body: { rating, duration_ms: Math.min(spent, MAX_REVIEW_MS) },
        })
        .catch(() =>
          toast.error("Could not save a review. That card stays due."),
        ),
    );
    setShown(false);
    if (index + 1 < cards.length) setIndex(index + 1);
    else onDone(pending.current, cards.length);
  };

  // Space or Enter shows the answer, 1 to 4 rate it. Fields and open dialogs keep their keys.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey || e.ctrlKey || e.altKey || cited || !card) return;
      const target = e.target instanceof Element ? e.target : null;
      if (target?.closest("input, textarea, select, [contenteditable]")) return;
      if (!shown && (e.key === " " || e.key === "Enter")) {
        if (target?.closest("button, a, summary")) return; // it clicks itself
        e.preventDefault();
        setShown(true);
      } else if (shown && ["1", "2", "3", "4"].includes(e.key)) {
        e.preventDefault();
        rate(Number(e.key));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (!card)
    return (
      <CaughtUp data={data} reviewed={reviewed} onAgain={() => onDone([], 0)} />
    );
  const code = codes.get(card.course_id);
  const sources = cardSources(card, citations);
  return (
    <div className="grid gap-4">
      <p role="status" className="text-muted-foreground">
        Card {index + 1} of {cards.length}
        {code && ` · ${code}`}
        {data.due_count > cards.length &&
          ` · ${data.due_count - cards.length} more due after these`}
      </p>
      <section
        aria-label="Card"
        className="grid min-h-48 content-start gap-4 rounded-xl bg-card p-5 ring-1 ring-foreground/10 sm:p-8"
      >
        <div className="text-lg font-medium">
          <Markdown>{card.front_md}</Markdown>
        </div>
        {shown && (
          <div className="grid gap-3 border-t pt-4">
            <Markdown>{card.back_md}</Markdown>
            {sources.length > 0 && (
              <div className="flex flex-wrap gap-1">
                {sources.map((c) => (
                  <SourceChip key={c.chunk_id} citation={c} onCite={setCited} />
                ))}
              </div>
            )}
          </div>
        )}
      </section>
      {shown ? (
        <div
          role="group"
          aria-label="How well did you recall it?"
          className="grid grid-cols-4 gap-2"
        >
          {RATINGS.map(({ rating, label }) => (
            <Button
              key={rating}
              variant={rating === 3 ? "default" : "outline"}
              aria-keyshortcuts={String(rating)}
              className="h-12 gap-1.5"
              onClick={() => rate(rating)}
            >
              {label}
              <span
                aria-hidden="true"
                className="hidden text-xs opacity-60 sm:inline"
              >
                {rating}
              </span>
            </Button>
          ))}
        </div>
      ) : (
        <Button
          aria-keyshortcuts="Space Enter"
          className="h-12 w-full sm:w-64 sm:justify-self-center"
          onClick={() => setShown(true)}
        >
          Show answer
        </Button>
      )}
      <p className="hidden text-center text-xs text-muted-foreground sm:block">
        Keys: Space shows the answer, 1 to 4 rate it.
      </p>
      <CitationDialog citation={cited} onClose={() => setCited(null)} />
    </div>
  );
}

/** Every due card, or one course's (`courseId`), reviewed in rounds of up to 50. */
export function ReviewPage({ courseId }: { courseId?: string }) {
  const navigate = useNavigate();
  const courses = useQuery(listCoursesOptions());
  const due = useQuery({
    ...getDueCardsOptions({ query: { course_id: courseId, limit: ROUND } }),
    refetchOnWindowFocus: false,
  });
  const [round, setRound] = useState(0);
  const [reviewed, setReviewed] = useState(0);
  const [checking, setChecking] = useState(false);
  const { refetch } = due;
  // A new round starts from the queue as it stands once every review has landed.
  const next = useCallback(
    async (pending: Promise<unknown>[], count: number) => {
      setChecking(true);
      setReviewed((n) => n + count);
      await Promise.allSettled(pending);
      await refetch();
      setRound((r) => r + 1);
      setChecking(false);
    },
    [refetch],
  );
  const codes = new Map((courses.data ?? []).map((c) => [c.id, c.code]));
  const filter = (courses.data?.length ?? 0) > 1 && (
    <NativeSelect
      aria-label="Course"
      value={courseId ?? ""}
      className={TAP_SELECT}
      onChange={(e) =>
        void navigate({
          to: "/review",
          search: { course: e.target.value || undefined },
        })
      }
    >
      <NativeSelectOption value="">All courses</NativeSelectOption>
      {courses.data?.map((c) => (
        <NativeSelectOption key={c.id} value={c.id}>
          {c.code}
        </NativeSelectOption>
      ))}
    </NativeSelect>
  );
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Review"
        description="Your flashcards that are due, the most overdue first."
        actions={filter}
      />
      {due.isPending || checking ? (
        <LoadingSkeleton rows={2} label="Loading cards" />
      ) : due.isError ? (
        <InlineError
          title="Could not load your cards"
          error={due.error}
          onRetry={() => refetch()}
        />
      ) : (
        <Session
          key={`${courseId ?? "all"}:${round}`}
          data={due.data}
          codes={codes}
          reviewed={reviewed}
          onDone={(pending, count) => void next(pending, count)}
        />
      )}
    </div>
  );
}
