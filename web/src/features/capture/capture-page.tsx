import { useRef, useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  ChevronRightIcon,
  FileTextIcon,
  ImageIcon,
  UploadIcon,
} from "lucide-react";
import {
  createCaptureMutation,
  getMeOptions,
  listCapturesInfiniteOptions,
  listCapturesInfiniteQueryKey,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import type { CaptureStatus } from "@studypilot/api-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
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
import { STATUS_LABEL } from "./format";
import { validateFile, validateText } from "./validate";

const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,application/pdf";
const PICKER =
  "cursor-pointer rounded-lg border bg-background px-2.5 py-1.5 hover:bg-muted";

export function CapturePage() {
  return (
    <div className="grid gap-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Capture</h1>
        <p className="text-sm text-muted-foreground">
          A photo, screenshot, PDF or pasted text. You review every deadline
          before it is saved.
        </p>
      </div>
      <CaptureForm />
      <RecentCaptures />
    </div>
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
          className="grid gap-4"
        >
          <div
            // Focusable, so a screenshot can be pasted here. Pastes into the textarea stay text.
            tabIndex={0}
            onPaste={(e) => {
              const pasted = e.clipboardData.files[0];
              if (pasted) {
                e.preventDefault();
                pick(pasted);
              }
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setDragging(true);
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              pick(e.dataTransfer.files[0]);
            }}
            data-testid="drop-zone"
            className={cn(
              "grid justify-items-center gap-3 rounded-lg border-2 border-dashed p-8 text-center outline-none focus-visible:border-ring",
              dragging && "border-primary bg-muted",
            )}
          >
            <UploadIcon className="size-6 text-muted-foreground" />
            {file ? (
              <p className="font-medium">{file.name}</p>
            ) : (
              <p>
                Drop an image or PDF here
                <span className="block text-muted-foreground">
                  or click here and paste a screenshot
                </span>
              </p>
            )}
            <div className="flex flex-wrap justify-center gap-2">
              <Label className={PICKER}>
                Choose file
                <input
                  type="file"
                  accept={ACCEPT}
                  className="sr-only"
                  onChange={(e) => pick(e.target.files?.[0])}
                />
              </Label>
              <Label className={PICKER}>
                Take photo
                <input
                  type="file"
                  accept="image/*"
                  capture="environment"
                  className="sr-only"
                  onChange={(e) => pick(e.target.files?.[0])}
                />
              </Label>
            </div>
          </div>

          <div className="grid gap-1.5">
            <Label htmlFor="text">Or paste text</Label>
            <Textarea
              id="text"
              rows={5}
              value={text}
              disabled={!!file}
              placeholder="An outline, an email or an announcement"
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
              className="w-full sm:w-64"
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
          <div className="flex gap-2">
            <Button type="submit" disabled={mutation.isPending}>
              {mutation.isPending ? "Uploading..." : "Capture"}
            </Button>
            {file && (
              <Button
                type="button"
                variant="outline"
                onClick={() => {
                  touch();
                  setFile(null);
                }}
              >
                Remove file
              </Button>
            )}
          </div>
        </form>
      </CardContent>
    </Card>
  );
}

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
  const tz = me.data?.user.timezone ?? "America/Toronto";
  const q = useInfiniteQuery({
    ...listCapturesInfiniteOptions({ query: { limit: 20 } }),
    // The generated helper reads `.query` off object page params, so null breaks it.
    initialPageParam: {},
    getNextPageParam: (last) =>
      last.next_cursor ? { query: { cursor: last.next_cursor } } : undefined,
  });
  const items = q.data?.pages.flatMap((p) => p.items) ?? [];
  return (
    <Card role="region" aria-label="Recent captures">
      <CardHeader>
        <CardTitle>Recent captures</CardTitle>
      </CardHeader>
      <CardContent>
        {q.isPending && <p>Loading...</p>}
        {q.isError && <p role="alert">Could not load captures.</p>}
        {q.data && items.length === 0 && (
          <p className="text-muted-foreground">No captures yet.</p>
        )}
        <ul className="divide-y">
          {items.map((c) => {
            const Icon =
              c.kind === "pdf" || c.kind === "image" ? ImageIcon : FileTextIcon;
            return (
              <li key={c.id}>
                <Link
                  to="/capture/$id"
                  params={{ id: c.id }}
                  className="flex items-center gap-3 py-2.5"
                >
                  <Icon className="size-4 shrink-0 text-muted-foreground" />
                  <span className="font-medium capitalize">{c.kind}</span>
                  <span className="truncate text-muted-foreground">
                    {formatInZone(c.created_at, tz)}
                  </span>
                  <Badge variant={STATUS_VARIANT[c.status]} className="ml-auto">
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
            className="mt-3"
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
