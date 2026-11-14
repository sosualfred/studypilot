import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "@tanstack/react-router";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Dialog } from "radix-ui";
import { toast } from "sonner";
import {
  EditorContent,
  useEditor,
  useEditorState,
  type Editor,
  type JSONContent,
} from "@tiptap/react";
import {
  BoldIcon,
  ChevronLeftIcon,
  ExternalLinkIcon,
  Heading2Icon,
  Heading3Icon,
  ItalicIcon,
  ListIcon,
  ListOrderedIcon,
  LoaderCircleIcon,
  Redo2Icon,
  SigmaIcon,
  SparklesIcon,
  SquareCodeIcon,
  TableIcon,
  Undo2Icon,
  XIcon,
} from "lucide-react";
import {
  generateNotesMutation,
  getNoteOptions,
  getTopicNotesOptions,
  listCoursesOptions,
  listTopicsOptions,
} from "@studypilot/api-client/react-query";
import type {
  Citation,
  NoteDetail,
  NoteWithCitationsOut,
  TopicNotesOut,
  TopicOut,
} from "@studypilot/api-client";
import { InlineError } from "@/components/inline-error";
import { LoadingSkeleton } from "@/components/loading-skeleton";
import { Markdown } from "@/components/markdown";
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
import { TAP, TAP_ICON, TAP_SELECT } from "@/features/courses/touch";
import { cn } from "@/lib/utils";
import { CitationDialog, SourceChip } from "./citations";
import {
  afterBlock,
  autosaver,
  draftNodes,
  isWebUrl,
  notesExtensions,
  plainText,
  seedDoc,
  topicTitle,
  type MathEdit,
  type SaveState,
} from "./notes-doc";

const FAILED: Record<string, string> = {
  budget_exhausted: "This month's AI budget for notes is spent.",
  model_unavailable: "The AI model did not answer. Try again in a moment.",
  invalid_output: "The draft did not cite its sources, so it was not kept.",
};

const SAVE_LABEL: Record<Exclude<SaveState, "stale">, string> = {
  saved: "Saved",
  unsaved: "Unsaved changes",
  saving: "Saving...",
  failed: "Not saved. Trying again.",
};

/**
 * The course's notes: one doc per topic, edited like any document, that AI drafts are inserted
 * into. Separate notes per topic (or week) let practice and tests target one of them, or all.
 */
export function CourseNotesPage({
  courseId,
  topicId,
}: {
  courseId: string;
  /** The topic whose notes are open; the first topic when not given. */
  topicId?: string;
}) {
  const navigate = useNavigate();
  const courses = useQuery(listCoursesOptions());
  const topics = useQuery(listTopicsOptions({ path: { course_id: courseId } }));
  const course = courses.data?.find((c) => c.id === courseId);
  const list = topics.data ?? [];
  const topic = list.find((t) => t.id === topicId) ?? list.at(0);
  return (
    <div className="grid gap-6">
      <PageHeader
        back={
          <Link
            to="/courses/$id"
            params={{ id: courseId }}
            className={BACK_LINK}
          >
            <ChevronLeftIcon className="size-4" />
            {course?.code ?? "Course"}
          </Link>
        }
        title={course ? `${course.code} notes` : "Notes"}
        description="A note for each topic. Edit it as you like, and ask the AI to draft from your materials, your own notes and the web."
      />
      {topics.isPending ? (
        <LoadingSkeleton rows={6} label="Loading the notes" />
      ) : topics.isError ? (
        <InlineError
          title="Could not load the topics"
          error={topics.error}
          onRetry={() => topics.refetch()}
        />
      ) : !topic ? (
        <p className="text-sm text-muted-foreground">
          Each topic has its own note. Add the course&apos;s topics on the{" "}
          <Link
            to="/courses/$id"
            params={{ id: courseId }}
            className="font-medium text-foreground underline"
          >
            course page
          </Link>{" "}
          first.
        </p>
      ) : (
        <div className="grid gap-4">
          <div
            className={cn(
              "grid grid-cols-[minmax(0,1fr)] gap-1.5 sm:max-w-xl",
              TAP_SELECT,
            )}
          >
            <Label htmlFor="notes-topic">Topic</Label>
            <NativeSelect
              id="notes-topic"
              className="w-full"
              value={topic.id}
              onChange={(e) =>
                void navigate({
                  to: "/courses/$id/notes",
                  params: { id: courseId },
                  search: { topic: e.target.value },
                })
              }
            >
              {list.map((t) => (
                <NativeSelectOption key={t.id} value={t.id}>
                  {topicTitle(t)}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <TopicNotes key={topic.id} topic={topic} />
        </div>
      )}
    </div>
  );
}

/** One topic's notes, fetched each time they open, so they start from the last saved version. */
function TopicNotes({ topic }: { topic: TopicOut }) {
  // Loaded once: a refetch would replace the doc under the cursor. Reload asks for it again.
  const notes = useQuery({
    ...getTopicNotesOptions({ path: { topic_id: topic.id } }),
    staleTime: Infinity,
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  if (notes.isPending)
    return <LoadingSkeleton rows={6} label="Loading the notes" />;
  if (notes.isError)
    return (
      <InlineError
        title="Could not load the notes"
        error={notes.error}
        onRetry={() => notes.refetch()}
      />
    );
  return (
    <NotesEditor
      key={notes.dataUpdatedAt}
      topic={topic}
      data={notes.data}
      onReload={() => void notes.refetch()}
    />
  );
}

function NotesEditor({
  topic,
  data,
  onReload,
}: {
  topic: TopicOut;
  data: TopicNotesOut;
  onReload: () => void;
}) {
  // Every passage the doc's chips cite; drafts add theirs as they go in. Read in handlers only.
  const [citations] = useState(
    () => new Map(data.citations.map((c) => [c.chunk_id, c])),
  );
  const [cited, setCited] = useState<Citation | null>(null);
  const [panel, setPanel] = useState(
    () => window.matchMedia?.("(min-width: 64rem)").matches ?? false,
  );
  const [saveState, setSaveState] = useState<SaveState>("saved");
  const [save] = useState(() =>
    autosaver(topic.id, data.version, setSaveState),
  );
  const [math, setMath] = useState<MathEdit | null>(null);
  const editor = useEditor({
    extensions: notesExtensions(setMath),
    content: (data.doc as JSONContent | null) ?? undefined,
    editorProps: {
      attributes: {
        class: "notes-doc",
        "aria-label": "Topic notes",
        role: "textbox",
        "aria-multiline": "true",
      },
    },
    onCreate: ({ editor }) => {
      if (!data.doc && editor.markdown)
        editor.commands.setContent(
          seedDoc(editor.markdown, data.seed, citations),
          { emitUpdate: false },
        );
      // At the end, so a draft inserted before the first click goes at the end.
      editor.commands.setTextSelection(editor.state.doc.content.size);
      save.track(editor.state.doc);
    },
    onUpdate: ({ editor }) => save.changed(editor.state.doc),
  });

  useEffect(() => {
    // Save when the tab is hidden or the page is left, and warn before losing a change.
    const onHide = () => {
      if (document.visibilityState === "hidden") void save.flush();
    };
    const onLeave = (e: BeforeUnloadEvent) => {
      if (save.pending()) e.preventDefault();
    };
    document.addEventListener("visibilitychange", onHide);
    window.addEventListener("beforeunload", onLeave);
    return () => {
      document.removeEventListener("visibilitychange", onHide);
      window.removeEventListener("beforeunload", onLeave);
      void save.flush(); // another topic, or leaving the page within the app
    };
  }, [save]);

  /** A chip opens its passage in the viewer, or its web page in a new tab. */
  const onClick = (e: React.MouseEvent) => {
    const el = (e.target as HTMLElement).closest<HTMLElement>(
      "[data-kind][data-ref]",
    );
    if (!el) return;
    const ref = el.dataset.ref ?? "";
    if (el.dataset.kind === "web") {
      if (isWebUrl(ref)) window.open(ref, "_blank", "noopener,noreferrer");
      return;
    }
    const c = citations.get(ref);
    if (c) setCited(c);
    else toast("This source is no longer in the course's materials.");
  };

  if (!editor) return null;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-start">
      <div className="grid min-w-0 gap-2">
        {saveState === "stale" && (
          <Alert variant="destructive">
            <AlertTitle>These notes changed somewhere else</AlertTitle>
            <AlertDescription>
              They were saved in another tab or on another device after you
              opened them, so your latest edits here were not saved. Copy what
              you need, then reload to get the latest.
            </AlertDescription>
            <div className="col-start-2 mt-2">
              <Button variant="outline" size="sm" onClick={onReload}>
                Reload
              </Button>
            </div>
          </Alert>
        )}
        <div className="min-w-0 rounded-xl bg-card text-card-foreground ring-1 ring-foreground/10">
          <Toolbar
            editor={editor}
            panel={panel}
            onPanel={() => setPanel((open) => !open)}
            onMath={() => setMath({ latex: "", pos: null, block: false })}
            saveState={saveState}
          />
          <div className="px-4 pb-6 sm:px-6" onClick={onClick}>
            <EditorContent editor={editor} />
          </div>
        </div>
      </div>
      {panel && (
        <DraftPanel
          editor={editor}
          topicId={topic.id}
          citations={citations}
          onCite={setCited}
          onClose={() => setPanel(false)}
        />
      )}
      <CitationDialog citation={cited} onClose={() => setCited(null)} />
      <MathDialog
        edit={math}
        onSave={(latex) => {
          if (!math) return;
          const chain = editor.chain().focus();
          const at = math.pos ?? undefined;
          if (math.pos === null) chain.insertInlineMath({ latex });
          else if (math.block) chain.updateBlockMath({ latex, pos: at });
          else chain.updateInlineMath({ latex, pos: at });
          chain.run();
          setMath(null);
        }}
        onClose={() => setMath(null)}
      />
    </div>
  );
}

/** Edit a formula's LaTeX, or write a new one. */
function MathDialog({
  edit,
  onSave,
  onClose,
}: {
  edit: MathEdit | null;
  onSave: (latex: string) => void;
  onClose: () => void;
}) {
  return (
    <Dialog.Root
      open={edit !== null}
      onOpenChange={(open) => !open && onClose()}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content className="fixed top-1/2 left-1/2 z-50 grid w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 rounded-lg border bg-background p-4 shadow-lg sm:max-w-md sm:p-6">
          {edit && (
            <form
              className="grid gap-4"
              onSubmit={(e) => {
                e.preventDefault();
                const latex = new FormData(e.currentTarget).get("latex");
                if (typeof latex === "string" && latex.trim())
                  onSave(latex.trim());
              }}
            >
              <Dialog.Title className="font-medium">
                {edit.pos === null ? "Add a formula" : "Edit the formula"}
              </Dialog.Title>
              <Dialog.Description className="text-sm text-muted-foreground">
                Write it in LaTeX, such as <code>x^2 + 1</code>. You can also
                type <code>$$x^2$$</code> in the notes.
              </Dialog.Description>
              <div className="grid gap-1.5">
                <Label htmlFor="math-latex">LaTeX</Label>
                <Input
                  id="math-latex"
                  name="latex"
                  defaultValue={edit.latex}
                  autoComplete="off"
                  spellCheck={false}
                  className="font-mono"
                  autoFocus
                />
              </div>
              <div className="flex justify-end gap-2">
                <Dialog.Close asChild>
                  <Button type="button" variant="ghost" className={TAP}>
                    Cancel
                  </Button>
                </Dialog.Close>
                <Button type="submit" className={TAP}>
                  Save
                </Button>
              </div>
            </form>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function ToolButton({
  label,
  active,
  disabled,
  onClick,
  children,
}: {
  label: string;
  active?: boolean;
  disabled?: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <Button
      type="button"
      variant={active ? "secondary" : "ghost"}
      size="icon"
      className={TAP_ICON}
      aria-label={label}
      title={label}
      aria-pressed={active}
      disabled={disabled}
      // Keep the selection in the doc while the button is pressed.
      onMouseDown={(e) => e.preventDefault()}
      onClick={onClick}
    >
      {children}
    </Button>
  );
}

function Toolbar({
  editor,
  panel,
  onPanel,
  onMath,
  saveState,
}: {
  editor: Editor;
  panel: boolean;
  onPanel: () => void;
  onMath: () => void;
  saveState: SaveState;
}) {
  const s = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      bold: e.isActive("bold"),
      italic: e.isActive("italic"),
      h2: e.isActive("heading", { level: 2 }),
      h3: e.isActive("heading", { level: 3 }),
      bullets: e.isActive("bulletList"),
      numbers: e.isActive("orderedList"),
      code: e.isActive("codeBlock"),
      table: e.isActive("table"),
      undo: e.can().undo(),
      redo: e.can().redo(),
    }),
  });
  const run = () => editor.chain().focus();
  return (
    <div
      role="toolbar"
      aria-label="Formatting"
      className="sticky top-0 z-10 flex flex-wrap items-center gap-1 rounded-t-xl border-b bg-card px-2 py-1.5"
    >
      {/* One row on a phone that scrolls sideways, with the status and the AI below it. */}
      <div className="flex items-center gap-1 overflow-x-auto max-sm:w-full">
        <ToolButton
          label="Undo"
          disabled={!s.undo}
          onClick={() => run().undo().run()}
        >
          <Undo2Icon />
        </ToolButton>
        <ToolButton
          label="Redo"
          disabled={!s.redo}
          onClick={() => run().redo().run()}
        >
          <Redo2Icon />
        </ToolButton>
        <ToolButton
          label="Heading"
          active={s.h2}
          onClick={() => run().toggleHeading({ level: 2 }).run()}
        >
          <Heading2Icon />
        </ToolButton>
        <ToolButton
          label="Subheading"
          active={s.h3}
          onClick={() => run().toggleHeading({ level: 3 }).run()}
        >
          <Heading3Icon />
        </ToolButton>
        <ToolButton
          label="Bold"
          active={s.bold}
          onClick={() => run().toggleBold().run()}
        >
          <BoldIcon />
        </ToolButton>
        <ToolButton
          label="Italic"
          active={s.italic}
          onClick={() => run().toggleItalic().run()}
        >
          <ItalicIcon />
        </ToolButton>
        <ToolButton
          label="Bulleted list"
          active={s.bullets}
          onClick={() => run().toggleBulletList().run()}
        >
          <ListIcon />
        </ToolButton>
        <ToolButton
          label="Numbered list"
          active={s.numbers}
          onClick={() => run().toggleOrderedList().run()}
        >
          <ListOrderedIcon />
        </ToolButton>
        <ToolButton
          label="Code block"
          active={s.code}
          onClick={() => run().toggleCodeBlock().run()}
        >
          <SquareCodeIcon />
        </ToolButton>
        <ToolButton label="Formula" onClick={onMath}>
          <SigmaIcon />
        </ToolButton>
        {/* ponytail: Tab adds a row; add column and delete buttons when tables get edited a lot. */}
        <ToolButton
          label="Table"
          active={s.table}
          onClick={() =>
            run().insertTable({ rows: 3, cols: 3, withHeaderRow: true }).run()
          }
        >
          <TableIcon />
        </ToolButton>
      </div>
      <span
        role="status"
        className="ml-auto px-2 text-xs text-muted-foreground"
      >
        {saveState === "stale" ? "Not saved" : SAVE_LABEL[saveState]}
      </span>
      <Button
        type="button"
        variant={panel ? "secondary" : "outline"}
        className={TAP}
        aria-pressed={panel}
        onClick={onPanel}
      >
        <SparklesIcon aria-hidden="true" />
        Draft with AI
      </Button>
    </div>
  );
}

/**
 * Ask for a draft on the open topic, then read it before inserting it. It goes after the block
 * the cursor is in (the end of the note until the student clicks in it). A selection is sent
 * with the request and can be replaced.
 */
function DraftPanel({
  editor,
  topicId,
  citations,
  onCite,
  onClose,
}: {
  editor: Editor;
  topicId: string;
  citations: Map<string, Citation>;
  onCite: (c: Citation) => void;
  onClose: () => void;
}) {
  const here = useEditorState({
    editor,
    selector: ({ editor: e }) => ({
      // A selected chip or formula has no text to send.
      selected:
        plainText(e.state.doc, e.state.selection.from, e.state.selection.to) !==
        "",
    }),
  });
  const box = useRef<HTMLElement>(null);
  useEffect(() => {
    // On a phone it opens above the doc, out of sight when the toolbar was used further down.
    box.current?.scrollIntoView?.({ block: "nearest" });
  }, []);
  const [instruction, setInstruction] = useState("");
  const [own, setOwn] = useState("");
  const [detail, setDetail] = useState<NoteDetail>("short");
  // Whether the draft was asked about selected text, which it can then replace.
  const [replaces, setReplaces] = useState(false);
  const [requestId, setRequestId] = useState<string | null>(null);
  const write = useMutation(generateNotesMutation());
  const draft = useQuery({
    ...getNoteOptions({ path: { note_id: requestId ?? "" } }),
    enabled: requestId !== null,
    // SSE NotesGenerated and NotesFailed refresh it too; this covers a dropped stream.
    refetchInterval: (q) =>
      q.state.data?.note.status === "writing" ? 3000 : false,
  });

  const ask = () => {
    const { doc, selection } = editor.state;
    const selected = plainText(doc, selection.from, selection.to) || undefined;
    write.mutate(
      {
        path: { topic_id: topicId },
        body: {
          detail,
          instruction: instruction || undefined,
          selection: selected,
          section: plainText(doc, 0, doc.content.size) || undefined,
          own_content: own || undefined,
        },
      },
      {
        onSuccess: (note) => {
          setReplaces(selected !== undefined);
          setRequestId(note.id);
        },
      },
    );
  };

  const insert = (data: NoteWithCitationsOut, replace: boolean) => {
    if (!editor.markdown) return;
    for (const c of data.citations) citations.set(c.chunk_id, c);
    const nodes = draftNodes(editor.markdown, data.note.paragraphs, citations);
    const { doc, selection } = editor.state;
    const chain = editor.chain().focus();
    if (replace && !selection.empty) chain.insertContent(nodes);
    else chain.insertContentAt(afterBlock(doc, selection.to), nodes);
    chain.run();
    setRequestId(null);
    setReplaces(false);
  };

  const note = draft.data?.note;
  const writing = write.isPending || note?.status === "writing";
  return (
    <aside
      ref={box}
      aria-labelledby="draft-title"
      className="order-first grid grid-cols-[minmax(0,1fr)] gap-4 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10 lg:sticky lg:top-4 lg:order-none lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto"
    >
      <div className="flex items-start justify-between gap-2">
        <div className="grid grid-cols-[minmax(0,1fr)] gap-1">
          <h2 id="draft-title" className="font-heading text-base font-semibold">
            Draft with AI
          </h2>
          <p className="text-muted-foreground">
            From your materials first, then your own notes and the web. You read
            it before it goes in.
          </p>
        </div>
        <Button
          variant="ghost"
          size="icon"
          className={TAP_ICON}
          aria-label="Close"
          onClick={onClose}
        >
          <XIcon />
        </Button>
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
        <Label htmlFor="draft-ask">What should it write?</Label>
        <Textarea
          id="draft-ask"
          rows={2}
          maxLength={1000}
          placeholder={
            here.selected
              ? "Simplify the selected text, add an example..."
              : "Leave empty for notes on the topic, or ask for something specific"
          }
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
        />
        {here.selected && (
          <p className="text-xs text-muted-foreground">
            Your selected text goes with the request.
          </p>
        )}
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
        <Label htmlFor="draft-own">Your own content (optional)</Label>
        <Textarea
          id="draft-own"
          rows={3}
          maxLength={20_000}
          placeholder="Paste your notes, a passage or links to use"
          value={own}
          onChange={(e) => setOwn(e.target.value)}
        />
      </div>
      <fieldset className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
        <legend className="mb-1.5 font-medium">Length</legend>
        <div className="flex gap-2">
          {(["short", "long"] as const).map((d) => (
            <Button
              key={d}
              type="button"
              variant={detail === d ? "secondary" : "outline"}
              className={TAP}
              aria-pressed={detail === d}
              onClick={() => setDetail(d)}
            >
              {d === "short" ? "Short" : "More detail"}
            </Button>
          ))}
        </div>
      </fieldset>
      <Button className={TAP} disabled={writing} onClick={ask}>
        {writing ? "Writing..." : note ? "Write another" : "Write draft"}
      </Button>
      {write.isError && (
        <InlineError title="Could not ask for a draft" error={write.error} />
      )}
      {writing && (
        <p
          role="status"
          className="flex items-center gap-2 text-muted-foreground"
        >
          <LoaderCircleIcon
            aria-hidden="true"
            className="size-4 animate-spin"
          />
          Reading your materials and searching the web. This can take a minute.
        </p>
      )}
      {draft.isError && (
        <InlineError
          title="Could not load the draft"
          error={draft.error}
          onRetry={() => draft.refetch()}
        />
      )}
      {note?.status === "failed" && (
        <Alert variant="destructive">
          <AlertTitle>Could not write the draft</AlertTitle>
          <AlertDescription>
            {FAILED[note.error_code ?? ""] ?? "Something went wrong."}
          </AlertDescription>
          <div className="col-start-2 mt-2">
            <Button
              variant="outline"
              size="sm"
              className="text-foreground"
              onClick={ask}
            >
              Try again
            </Button>
          </div>
        </Alert>
      )}
      {note?.status === "ready" && draft.data && (
        <section
          aria-label="Draft"
          className="grid grid-cols-[minmax(0,1fr)] gap-3 border-t pt-4"
        >
          <DraftText data={draft.data} onCite={onCite} />
          <div className="flex flex-wrap gap-2">
            {replaces && (
              <Button className={TAP} onClick={() => insert(draft.data, true)}>
                Replace selection
              </Button>
            )}
            <Button
              variant={replaces ? "outline" : "default"}
              className={TAP}
              onClick={() => insert(draft.data, false)}
            >
              Insert
            </Button>
            <Button
              variant="ghost"
              className={TAP}
              onClick={() => {
                setRequestId(null);
                setReplaces(false);
              }}
            >
              Discard
            </Button>
          </div>
        </section>
      )}
    </aside>
  );
}

/** The draft's paragraphs, each followed by its sources: passages, web pages and your notes. */
function DraftText({
  data,
  onCite,
}: {
  data: NoteWithCitationsOut;
  onCite: (c: Citation) => void;
}) {
  const byId = new Map(data.citations.map((c) => [c.chunk_id, c]));
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-3">
      {data.note.paragraphs.map((p, i) => (
        <div key={i} className="grid grid-cols-[minmax(0,1fr)] gap-1.5">
          <Markdown>{p.text_md}</Markdown>
          <p className="flex flex-wrap gap-1">
            {p.chunk_ids.map((id) => {
              const c = byId.get(id);
              return c && <SourceChip key={id} citation={c} onCite={onCite} />;
            })}
            {(p.links ?? []).map((l) => (
              <a
                key={l.url}
                href={isWebUrl(l.url) ? l.url : undefined}
                target="_blank"
                rel="noopener noreferrer"
                title={l.title}
                className="inline-flex min-h-8 max-w-full items-center gap-1 rounded-md border px-2 text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-6"
              >
                <ExternalLinkIcon
                  aria-hidden="true"
                  className="size-3 shrink-0"
                />
                <span className="truncate">{l.title}</span>
                <span className="sr-only"> (opens in a new tab)</span>
              </a>
            ))}
            {p.from_student && (
              <span className="inline-flex min-h-8 items-center rounded-md border border-dashed px-2 text-xs text-muted-foreground sm:min-h-6">
                Your notes
              </span>
            )}
          </p>
        </div>
      ))}
    </div>
  );
}
