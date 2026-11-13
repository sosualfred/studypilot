import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  CameraIcon,
  ChevronRightIcon,
  FileTextIcon,
  FileUpIcon,
  ImageIcon,
  LoaderCircleIcon,
  TypeIcon,
  UploadIcon,
  XIcon,
} from "lucide-react";
import {
  createCaptureMutation,
  getMeOptions,
  listCapturesInfiniteOptions,
  listCapturesInfiniteQueryKey,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import type { CaptureKind, CaptureStatus } from "@studypilot/api-client";
import { Badge } from "@/components/ui/badge";
import { Button, buttonVariants } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { Textarea } from "@/components/ui/textarea";
import { problemMessage } from "@/lib/api";
import { formatInZone } from "@/lib/time";
import { cn } from "@/lib/utils";
import { PageHeader } from "@/features/courses/stand-ins";
import { TAP, TAP_ICON, TAP_SELECT } from "@/features/courses/touch";
import { STATUS_LABEL } from "./format";
import { MB, fileKind, validateFile, validateText } from "./validate";

const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,application/pdf";

export function CapturePage() {
  return (
    <div className="grid gap-6">
      <PageHeader
        title="Capture"
        description="A photo, screenshot, PDF or pasted text. You review every deadline before it is saved."
      />
      <CaptureForm />
      <RecentCaptures />
    </div>
  );
}

/** A file picker that looks like a button: the label is the tap target, the input stays real. */
function Picker({
  icon,
  label,
  accept,
  capture,
  primary,
  className,
  onFile,
}: {
  icon: ReactNode;
  label: string;
  accept: string;
  capture?: "environment";
  primary?: boolean;
  className?: string;
  onFile: (file: File | undefined) => void;
}) {
  return (
    <label
      className={cn(
        buttonVariants({ variant: primary ? "default" : "outline" }),
        "h-11 cursor-pointer has-[input:focus-visible]:border-ring has-[input:focus-visible]:ring-3 has-[input:focus-visible]:ring-ring/50 sm:h-8",
        className,
      )}
    >
      {icon}
      {label}
      <input
        type="file"
        accept={accept}
        capture={capture}
        className="sr-only"
        onChange={(e) => {
          onFile(e.target.files?.[0]);
          // Cleared, so choosing the same file again still counts as a change.
          e.target.value = "";
        }}
      />
    </label>
  );
}

function CaptureForm() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const courses = useQuery(listCoursesOptions());
  const mutation = useMutation(createCaptureMutation());
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [courseId, setCourseId] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  // One key per user submission: kept across retries, renewed on any change.
  const key = useRef<string | null>(null);
  const touch = () => {
    key.current = null;
    setError(null);
  };

  const pick = (f: File | undefined) => {
    touch();
    if (!f) return;
    const problem = validateFile(f);
    if (problem) {
      setFile(null);
      setError(problem);
      return;
    }
    setFile(f);
    setText("");
  };

  // A screenshot pasted anywhere on the page. Pastes into a text field stay text.
  const onPaste = useEffectEvent((e: ClipboardEvent) => {
    const target = e.target as HTMLElement | null;
    const typing =
      target?.closest("textarea, [contenteditable=true]") ||
      (target instanceof HTMLInputElement && target.type !== "file");
    const pasted = e.clipboardData?.files[0];
    if (typing || !pasted) return;
    e.preventDefault();
    pick(pasted);
  });
  useEffect(() => {
    const listener = (e: ClipboardEvent) => onPaste(e);
    document.addEventListener("paste", listener);
    return () => document.removeEventListener("paste", listener);
  }, []);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem = file ? validateFile(file) : validateText(text);
    if (problem) {
      setError(problem);
      return;
    }
    key.current ??= crypto.randomUUID();
    try {
      const created = await mutation.mutateAsync({
        body: {
          ...(file ? { file } : { text }),
          ...(courseId ? { course_id: courseId } : {}),
        },
        headers: { "idempotency-key": key.current },
      });
      key.current = null;
      await queryClient.invalidateQueries({
        queryKey: listCapturesInfiniteQueryKey(),
      });
      await navigate({ to: "/capture/$id", params: { id: created.id } });
    } catch (err) {
      setError(problemMessage(err, "Upload failed. Try again."));
    }
  };

  return (
    <Card>
      <CardContent>
        <form
          onSubmit={submit}
          noValidate
          aria-label="New capture"
          className="grid gap-5"
        >
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                setDragging(false);
              }
            }}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              pick(e.dataTransfer.files[0]);
            }}
            data-testid="drop-zone"
            className={cn(
              "grid gap-4 rounded-xl border-2 border-dashed p-4 transition-colors sm:p-6",
              dragging && "border-primary bg-muted",
            )}
          >
            {file ? (
              <div className="flex items-center gap-3 rounded-lg border bg-background p-3">
                {fileKind(file) === "pdf" ? (
                  <FileTextIcon className="size-5 shrink-0 text-muted-foreground" />
                ) : (
                  <ImageIcon className="size-5 shrink-0 text-muted-foreground" />
                )}
                <div className="min-w-0 flex-1">
                  <p className="font-medium wrap-anywhere">{file.name}</p>
                  <p className="text-xs text-muted-foreground">
                    {(file.size / MB).toFixed(1)} MB
                  </p>
                </div>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  aria-label="Remove file"
                  title="Remove file"
                  className={TAP_ICON}
                  onClick={() => {
                    touch();
                    setFile(null);
                  }}
                >
                  <XIcon />
                </Button>
              </div>
            ) : (
              <div className="grid justify-items-center gap-1 text-center">
                <UploadIcon className="mb-1 size-6 text-muted-foreground" />
                <p className="font-medium">
                  <span className="pointer-coarse:hidden">
                    Drop an image or PDF here, or paste a screenshot
                  </span>
                  <span className="hidden pointer-coarse:inline">
                    Take a photo of the page, or choose a file
                  </span>
                </p>
                <p className="text-xs text-muted-foreground">
                  JPEG, PNG, WebP, HEIC or PDF. Images up to 15 MB, PDFs up to
                  25 MB.
                </p>
              </div>
            )}
            <div className="grid gap-2 sm:flex sm:justify-center">
              {/* The camera input only on touch screens; elsewhere it is just an image picker. */}
              <Picker
                icon={<CameraIcon />}
                label="Take photo"
                accept="image/*"
                capture="environment"
                primary
                className="pointer-fine:hidden"
                onFile={pick}
              />
              <Picker
                icon={<FileUpIcon />}
                label={file ? "Choose another file" : "Choose file"}
                accept={ACCEPT}
                onFile={pick}
              />
            </div>
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor="text">Or paste text</Label>
            <Textarea
              id="text"
              rows={5}
              value={text}
              disabled={!!file}
              placeholder={
                file
                  ? "Remove the file to paste text instead"
                  : "An outline, an email or an announcement"
              }
              onChange={(e) => {
                touch();
                setText(e.target.value);
              }}
            />
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor="course">Course (optional)</Label>
            <NativeSelect
              id="course"
              className={cn("w-full sm:w-64", TAP_SELECT)}
              value={courseId}
              onChange={(e) => {
                touch();
                setCourseId(e.target.value);
              }}
            >
              <NativeSelectOption value="">None</NativeSelectOption>
              {courses.data?.map((c) => (
                <NativeSelectOption key={c.id} value={c.id}>
                  {c.code}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>

          {error && (
            <p role="alert" className="text-sm text-destructive">
              {error}
            </p>
          )}
          <p aria-live="polite" className="sr-only">
            {mutation.isPending ? "Uploading your capture." : ""}
          </p>
          <Button
            type="submit"
            className={cn(TAP, "w-full sm:w-fit")}
            disabled={mutation.isPending}
          >
            {mutation.isPending ? (
              <>
                <LoaderCircleIcon className="motion-safe:animate-spin" />
                Uploading...
              </>
            ) : (
              "Capture"
            )}
          </Button>
        </form>
      </CardContent>
    </Card>
  );
}

const KIND: Record<CaptureKind, { label: string; icon: ReactNode }> = {
  image: { label: "Image", icon: <ImageIcon className="size-4" /> },
  pdf: { label: "PDF", icon: <FileTextIcon className="size-4" /> },
  text: { label: "Text", icon: <TypeIcon className="size-4" /> },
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

function RecentCaptures() {
  const me = useQuery(getMeOptions());
  const courses = useQuery(listCoursesOptions());
  const tz = me.data?.user.timezone ?? "America/Toronto";
  const q = useInfiniteQuery({
    ...listCapturesInfiniteOptions({ query: { limit: 20 } }),
    // The generated helper reads `.query` off object page params, so null breaks it.
    initialPageParam: {},
    getNextPageParam: (last) =>
      last.next_cursor ? { query: { cursor: last.next_cursor } } : undefined,
  });
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  const code = (id: string | null) =>
    courses.data?.find((c) => c.id === id)?.code;
  return (
    <Card role="region" aria-labelledby="recent-captures">
      <CardHeader>
        <CardTitle>
          <h2 id="recent-captures">Recent captures</h2>
        </CardTitle>
      </CardHeader>
      <CardContent>
        {q.isPending && <p>Loading...</p>}
        {q.isError && <p role="alert">Could not load captures.</p>}
        {q.data && items.length === 0 && (
          <p className="text-muted-foreground">
            No captures yet. Each one shows up here with its status.
          </p>
        )}
        <ul className="grid gap-1">
          {items.map((c) => {
            const course = code(c.course_id);
            const working =
              c.status === "received" || c.status === "extracting";
            return (
              <li key={c.id}>
                <Link
                  to="/capture/$id"
                  params={{ id: c.id }}
                  className="-mx-2 flex min-h-12 items-center gap-3 rounded-lg px-2 py-2 outline-none hover:bg-muted/50 focus-visible:ring-3 focus-visible:ring-ring/50"
                >
                  <span className="grid size-9 shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground">
                    {KIND[c.kind].icon}
                  </span>
                  <span className="grid min-w-0 flex-1">
                    <span className="truncate font-medium">
                      {KIND[c.kind].label}
                      {course && ` · ${course}`}
                    </span>
                    <span className="truncate text-sm text-muted-foreground">
                      {formatInZone(c.created_at, tz)}
                    </span>
                  </span>
                  <Badge variant={STATUS_VARIANT[c.status]}>
                    {working && (
                      <LoaderCircleIcon className="motion-safe:animate-spin" />
                    )}
                    {STATUS_LABEL[c.status]}
                  </Badge>
                  <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground" />
                </Link>
              </li>
            );
          })}
        </ul>
        {q.hasNextPage && (
          <Button
            variant="outline"
            className={cn(TAP, "mt-3 w-full sm:w-auto")}
            disabled={q.isFetchingNextPage}
            onClick={() => void q.fetchNextPage()}
          >
            Load more
          </Button>
        )}
      </CardContent>
    </Card>
  );
}
