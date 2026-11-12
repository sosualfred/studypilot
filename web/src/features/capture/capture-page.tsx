import { useRef, useState } from "react";
import {
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import {
  createCaptureMutation,
  getMeOptions,
  listCapturesInfiniteOptions,
  listCapturesInfiniteQueryKey,
  listCoursesOptions,
} from "@studypilot/api-client/react-query";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import type { Problem } from "@/lib/api";
import { STATUS_LABEL, formatInZone } from "./format";
import { validateFile, validateText } from "./validate";

const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,application/pdf";

export function CapturePage() {
  return (
    <>
      <h1 className="mb-4 text-xl font-semibold">Capture</h1>
      <CaptureForm />
      <RecentCaptures />
    </>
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
      const p = err as Problem;
      setError(p.detail ?? p.title ?? "Upload failed. Try again.");
    }
  };

  return (
    <form
      onSubmit={submit}
      noValidate
      aria-label="New capture"
      className="mb-8 grid gap-4"
    >
      <div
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
        className={`grid gap-2 rounded-lg border-2 border-dashed p-6 text-center text-sm ${
          dragging ? "border-primary bg-muted" : ""
        }`}
      >
        <p>{file ? file.name : "Drop an image or PDF here"}</p>
        <div className="flex flex-wrap justify-center gap-2">
          <Label className="cursor-pointer rounded-lg border px-2.5 py-1.5">
            Choose file
            <input
              type="file"
              accept={ACCEPT}
              className="sr-only"
              onChange={(e) => pick(e.target.files?.[0])}
            />
          </Label>
          <Label className="cursor-pointer rounded-lg border px-2.5 py-1.5">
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
        <textarea
          id="text"
          rows={5}
          value={text}
          disabled={!!file}
          onChange={(e) => {
            touch();
            setText(e.target.value);
          }}
          className="rounded-lg border border-input bg-transparent px-2.5 py-1.5 text-sm"
        />
      </div>

      <div className="grid gap-1.5">
        <Label htmlFor="course">Course (optional)</Label>
        <select
          id="course"
          value={courseId}
          onChange={(e) => {
            touch();
            setCourseId(e.target.value);
          }}
          className="h-8 rounded-lg border border-input bg-transparent px-2.5 text-sm"
        >
          <option value="">None</option>
          {courses.data?.map((c) => (
            <option key={c.id} value={c.id}>
              {c.code}
            </option>
          ))}
        </select>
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
  );
}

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
    <section aria-label="Recent captures">
      <h2 className="mb-2 font-semibold">Recent captures</h2>
      {q.isPending && <p>Loading...</p>}
      {q.isError && <p role="alert">Could not load captures.</p>}
      {q.data && items.length === 0 && <p>No captures yet.</p>}
      <ul className="grid gap-2">
        {items.map((c) => (
          <li key={c.id}>
            <Link
              to="/capture/$id"
              params={{ id: c.id }}
              className="flex flex-wrap gap-x-3 rounded-lg border p-3 text-sm"
            >
              <span className="font-medium capitalize">{c.kind}</span>
              <span>{STATUS_LABEL[c.status]}</span>
              <span className="text-muted-foreground">
                {formatInZone(c.created_at, tz)}
              </span>
            </Link>
          </li>
        ))}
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
    </section>
  );
}
