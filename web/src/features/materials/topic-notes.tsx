import { useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Dialog } from "radix-ui";
import {
  ChevronRightIcon,
  ExternalLinkIcon,
  LoaderCircleIcon,
  XIcon,
} from "lucide-react";
import {
  generateNotesMutation,
  getTopicNotesOptions,
} from "@studypilot/api-client/react-query";
import type {
  Citation,
  NoteDetail,
  NoteOut,
  TopicNotesOut,
} from "@studypilot/api-client";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Markdown } from "@/components/markdown";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { TAP, TAP_ICON } from "@/features/courses/touch";

const FAILED: Record<string, string> = {
  budget_exhausted: "This month's AI budget for notes is spent.",
  model_unavailable: "The AI model did not answer. Try again in a moment.",
  invalid_output: "The draft did not cite your materials, so it was not kept.",
};

/** "Week 3, slide 4" or "Outline, page 2". */
const where = (c: Citation) =>
  [
    c.material_title,
    c.slide_no != null
      ? `slide ${c.slide_no}`
      : c.page_no != null && `page ${c.page_no}`,
  ]
    .filter(Boolean)
    .join(", ");

const isPdfPage = (c: Citation) =>
  c.mime === "application/pdf" && c.page_no != null;

/** Opens in the browser's own viewer, at the page for a PDF. */
const fileHref = (c: Citation) =>
  `/api/materials/${c.material_id}/file${isPdfPage(c) ? `#page=${c.page_no}` : ""}`;

/**
 * The passage on its page, outlined, with its text as the material has it. The page scrolls in
 * its own pane, so the title and Close stay in view. Slides and documents show the text only.
 */
export function CitationDialog({
  citation: c,
  onClose,
}: {
  citation: Citation | null;
  onClose: () => void;
}) {
  const pane = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLSpanElement>(null);
  const src =
    c &&
    (isPdfPage(c)
      ? `/api/materials/${c.material_id}/file?page=${c.page_no}`
      : c.mime.startsWith("image/")
        ? `/api/materials/${c.material_id}/file`
        : null);
  const bbox = c && isPdfPage(c) ? c.bbox : null;
  return (
    <Dialog.Root open={c != null} onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-50 grid max-h-[calc(100dvh-2rem)] w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-lg border bg-background p-4 shadow-lg sm:max-w-2xl sm:p-6">
          {c && (
            <>
              <div className="flex items-start gap-2">
                <div className="grid min-w-0 flex-1 gap-1">
                  <Dialog.Title className="font-medium wrap-break-word">
                    {where(c)}
                  </Dialog.Title>
                  <Dialog.Description className="text-sm text-muted-foreground wrap-break-word">
                    {c.heading_path.join(" › ") || "The cited passage"}
                  </Dialog.Description>
                </div>
                <Dialog.Close asChild>
                  <Button
                    variant="ghost"
                    size="icon"
                    className={TAP_ICON}
                    aria-label="Close"
                  >
                    <XIcon />
                  </Button>
                </Dialog.Close>
              </div>
              {src && (
                <div
                  ref={pane}
                  className="max-h-[60dvh] overflow-y-auto rounded-md border bg-muted"
                >
                  <div className="relative">
                    <img
                      src={src}
                      alt={
                        bbox ? `${where(c)}, the passage outlined` : where(c)
                      }
                      className="block w-full"
                      onLoad={() => {
                        const p = pane.current;
                        const b = box.current;
                        if (p && b)
                          p.scrollTop =
                            b.offsetTop +
                            b.offsetHeight / 2 -
                            p.clientHeight / 2;
                      }}
                    />
                    {bbox && (
                      <span
                        ref={box}
                        data-testid="passage-box"
                        aria-hidden="true"
                        className="absolute rounded-sm border-2 border-amber-500 bg-amber-300/30"
                        style={{
                          left: `${bbox[0] * 100}%`,
                          top: `${bbox[1] * 100}%`,
                          width: `${(bbox[2] - bbox[0]) * 100}%`,
                          height: `${(bbox[3] - bbox[1]) * 100}%`,
                        }}
                      />
                    )}
                  </div>
                </div>
              )}
              {/* ponytail: plain text, so a table shows as its rows; remark-gfm would render it. */}
              <p className="rounded-md bg-muted/50 p-3 text-sm whitespace-pre-wrap wrap-break-word">
                {c.text}
              </p>
              <a
                href={fileHref(c)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex w-fit items-center gap-1 rounded-sm text-sm font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
              >
                Open the file
                <ExternalLinkIcon aria-hidden="true" className="size-3.5" />
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

/** A source under a paragraph or a card: its material and page, numbered when `n` is set. */
export function SourceChip({
  citation: c,
  n,
  onCite,
}: {
  citation: Citation;
  n?: number;
  onCite: (c: Citation) => void;
}) {
  return (
    <button
      type="button"
      aria-label={`Source${n ? ` ${n}` : ""}: ${where(c)}`}
      title={where(c)}
      onClick={() => onCite(c)}
      className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-md border px-2 text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-6"
    >
      {n && <span className="font-medium text-foreground">[{n}]</span>}
      <span className="text-left">{where(c)}</span>
    </button>
  );
}

/** The paragraphs, each followed by its sources, numbered in the order they are first cited. */
function NoteText({
  note,
  citations,
  onCite,
}: {
  note: NoteOut;
  citations: Citation[];
  onCite: (c: Citation) => void;
}) {
  const byId = new Map(citations.map((c) => [c.chunk_id, c]));
  const numbers = new Map<string, number>();
  for (const p of note.paragraphs)
    for (const id of p.chunk_ids)
      if (!numbers.has(id)) numbers.set(id, numbers.size + 1);
  return (
    <div className="flex flex-col gap-3">
      {note.paragraphs.map((p, i) => (
        <div key={i} className="flex flex-col gap-1.5">
          <Markdown>{p.text_md}</Markdown>
          <p className="flex flex-wrap gap-1">
            {p.chunk_ids.map((id) => {
              const c = byId.get(id);
              return (
                c && (
                  <SourceChip
                    key={id}
                    citation={c}
                    n={numbers.get(id)}
                    onCite={onCite}
                  />
                )
              );
            })}
          </p>
        </div>
      ))}
    </div>
  );
}

function Notes({
  data,
  view,
  asking,
  onAsk,
  onView,
  onCite,
}: {
  data: TopicNotesOut;
  view: NoteDetail;
  /** The detail of a request still on its way to the server. */
  asking: NoteDetail | null;
  onAsk: (detail: NoteDetail) => void;
  onView: (detail: NoteDetail) => void;
  onCite: (c: Citation) => void;
}) {
  const of = (d: NoteDetail) => data.notes.filter((n) => n.detail === d);
  const latest = of(view)[0];
  const ready = of(view).find((n) => n.status === "ready");
  const writing = asking === view || latest?.status === "writing";
  const failed = !writing && latest?.status === "failed" ? latest : null;
  const hasLong = of("long").length > 0;
  return (
    <>
      {view === "short" && !ready && !writing && !failed && (
        <p className="text-muted-foreground">
          Notes on this topic, written from your materials, with the source of
          each paragraph.
        </p>
      )}
      <div className="flex flex-wrap gap-2">
        {view === "short" && !ready && !writing && !failed && (
          <Button className={TAP} onClick={() => onAsk("short")}>
            Write notes
          </Button>
        )}
        {view === "short" && ready && (
          <Button
            variant="outline"
            className={TAP}
            onClick={() => (hasLong ? onView("long") : onAsk("long"))}
          >
            More detail
          </Button>
        )}
        {view === "long" && (
          <Button
            variant="outline"
            className={TAP}
            onClick={() => onView("short")}
          >
            Shorter
          </Button>
        )}
        {ready && !writing && (
          <Button variant="ghost" className={TAP} onClick={() => onAsk(view)}>
            Rewrite
          </Button>
        )}
      </div>
      {writing && (
        <p
          role="status"
          className="flex items-center gap-2 text-muted-foreground"
        >
          <LoaderCircleIcon
            aria-hidden="true"
            className="size-4 animate-spin"
          />
          {view === "long" ? "Writing more detail." : "Writing notes."} This can
          take a minute.
        </p>
      )}
      {failed && (
        <Alert variant="destructive">
          <AlertTitle>Could not write the notes</AlertTitle>
          <AlertDescription>
            {FAILED[failed.error_code ?? ""] ?? "Something went wrong."}
          </AlertDescription>
          <div className="col-start-2 mt-2">
            <Button
              variant="outline"
              size="sm"
              className="text-foreground"
              onClick={() => onAsk(view)}
            >
              Try again
            </Button>
          </div>
        </Alert>
      )}
      {ready && (
        <NoteText note={ready} citations={data.citations} onCite={onCite} />
      )}
    </>
  );
}

/** A topic's notes, folded away until opened. Each paragraph cites the passages it came from. */
export function TopicNotes({ topicId }: { topicId: string }) {
  const [open, setOpen] = useState(false);
  const [view, setView] = useState<NoteDetail>("short");
  const [cited, setCited] = useState<Citation | null>(null);
  const options = getTopicNotesOptions({ path: { topic_id: topicId } });
  const notes = useQuery({
    ...options,
    enabled: open,
    // SSE NotesGenerated and NotesFailed refresh it too; this covers a dropped stream.
    refetchInterval: (q) =>
      q.state.data?.notes.some((n) => n.status === "writing") ? 5000 : false,
  });
  const queryClient = useQueryClient();
  const write = useMutation({
    ...generateNotesMutation(),
    onSuccess: () =>
      queryClient.invalidateQueries({ queryKey: options.queryKey }),
  });
  const ask = (detail: NoteDetail) => {
    setView(detail);
    write.mutate({ path: { topic_id: topicId }, body: { detail } });
  };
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
        Notes
      </summary>
      <div className="flex flex-col gap-3 pt-2">
        {notes.isPending ? (
          <LoadingSkeleton rows={2} label="Loading notes" />
        ) : notes.isError ? (
          <InlineError
            title="Could not load the notes"
            error={notes.error}
            onRetry={() => notes.refetch()}
          />
        ) : (
          <Notes
            data={notes.data}
            view={view}
            asking={
              write.isPending ? (write.variables.body?.detail ?? "short") : null
            }
            onAsk={ask}
            onView={setView}
            onCite={setCited}
          />
        )}
        {write.isError && (
          <InlineError title="Could not ask for notes" error={write.error} />
        )}
      </div>
      <CitationDialog citation={cited} onClose={() => setCited(null)} />
    </details>
  );
}
