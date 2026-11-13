import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  CircleAlertIcon,
  CircleCheckIcon,
  ClockIcon,
  FileCodeIcon,
  FileImageIcon,
  FileSpreadsheetIcon,
  FileTextIcon,
  GlobeIcon,
  LoaderCircleIcon,
  PresentationIcon,
  RotateCcwIcon,
} from "lucide-react";
import {
  archiveMaterialMutation,
  listMaterialsOptions,
  retryMaterialMutation,
  updateMaterialMutation,
  uploadMaterialMutation,
} from "@studypilot/api-client/react-query";
import type {
  AssignmentStatus,
  MaterialKind,
  MaterialOut,
  MaterialPatch,
  MaterialStatus,
} from "@studypilot/api-client";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  NativeSelect,
  NativeSelectOption,
} from "@/components/ui/native-select";
import { problemMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { ConfirmArchive } from "@/features/courses/confirm-archive";
import { Section } from "@/features/courses/section";
import { TAP, TAP_SELECT } from "@/features/courses/touch";
import { DropPrompt, FileDrop } from "./file-drop";

const KIND_LABEL: Record<MaterialKind, string> = {
  lecture: "Lecture",
  notes: "Notes",
  assignment: "Assignment",
  past_exam: "Past exam",
  worked_example: "Worked example",
  outline: "Outline",
  reading: "Reading",
  other: "Other",
};

const STATUS_LABEL: Record<MaterialStatus, string> = {
  uploaded: "Uploaded",
  ingesting: "Reading",
  indexed: "Ready",
  failed: "Failed",
};

const STATUS_ICON = {
  uploaded: ClockIcon,
  ingesting: LoaderCircleIcon,
  indexed: CircleCheckIcon,
  failed: CircleAlertIcon,
} satisfies Record<MaterialStatus, unknown>;

/** MaterialFailed reason codes (EVENTS.md), shown as `error_code`. */
const FAILURE: Record<string, string> = {
  parse_failed: "Could not read this file. Check that it opens, then retry.",
};
const FAILED =
  "Something went wrong while reading it. Retry, or upload it again.";

// API.md 9; the server checks the contents too.
const ALLOWED = [
  "pdf",
  "pptx",
  "docx",
  "xlsx",
  "csv",
  "html",
  "htm",
  "jpg",
  "jpeg",
  "png",
  "webp",
  "heic",
  "heif",
  "md",
  "txt",
  "java",
  "py",
  "ts",
  "js",
  "c",
  "cpp",
];
const MACROS = ["docm", "pptm", "dotm", "potm", "ppsm", "xlsm", "xltm", "xlam"];
const MAX_BYTES = 50 * 1024 * 1024;

/** An error message, or null when the file can be uploaded. */
function materialFileError(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (MACROS.includes(ext)) {
    return "Files with macros are not accepted. Save it as .docx, .pptx or .xlsx.";
  }
  if (!file.name.includes(".") || !ALLOWED.includes(ext)) {
    return "Upload a PDF, PPTX, DOCX, XLSX, CSV, web page, image, Markdown, text or code file (.java, .py, .ts, .js, .c, .cpp).";
  }
  if (file.size > MAX_BYTES) return "Materials can be up to 50 MB.";
  return null;
}

const mb = (bytes: number) => `${(bytes / 1024 / 1024).toFixed(1)} MB`;

const size = (m: MaterialOut) =>
  [
    m.page_count !== null &&
      `${m.page_count} ${m.mime.includes("presentation") ? "slide" : "page"}${m.page_count === 1 ? "" : "s"}`,
    mb(m.size_bytes),
  ]
    .filter(Boolean)
    .join(", ");

function FileIcon({ mime }: { mime: string }) {
  const className = "mt-0.5 size-5 shrink-0 text-muted-foreground";
  if (mime.includes("presentation")) {
    return <PresentationIcon className={className} />;
  }
  if (mime.startsWith("image/")) return <FileImageIcon className={className} />;
  if (mime.includes("spreadsheet") || mime === "text/csv") {
    return <FileSpreadsheetIcon className={className} />;
  }
  if (mime === "text/html") return <GlobeIcon className={className} />;
  if (mime.startsWith("text/x-") || mime === "text/javascript") {
    return <FileCodeIcon className={className} />;
  }
  return <FileTextIcon className={className} />;
}

/** "3 ready, 1 reading, 1 failed": announced as files move along. */
function tally(list: MaterialOut[]) {
  const count = (...s: MaterialStatus[]) =>
    list.filter((m) => s.includes(m.status)).length;
  return (
    [
      [count("indexed"), "ready"],
      [count("uploaded", "ingesting"), "reading"],
      [count("failed"), "failed"],
    ] as const
  )
    .filter(([n]) => n > 0)
    .map(([n, label]) => `${n} ${label}`)
    .join(", ");
}

/** On the course page: upload course files, set their kind, and track assignments. */
export function MaterialsSection({ courseId }: { courseId: string }) {
  const queryClient = useQueryClient();
  const materials = useQuery({
    ...listMaterialsOptions({ path: { course_id: courseId } }),
    // ponytail: polling while a file is read; SSE MaterialIndexed and MaterialFailed also refresh.
    refetchInterval: (query) =>
      query.state.data?.some((m) =>
        ["uploaded", "ingesting"].includes(m.status),
      )
        ? 5000
        : false,
  });
  const upload = useMutation(uploadMaterialMutation());
  const update = useMutation(updateMaterialMutation());
  const archive = useMutation(archiveMaterialMutation());
  const retry = useMutation(retryMaterialMutation());
  const [file, setFile] = useState<File | null>(null);
  const [kind, setKind] = useState<MaterialKind>("lecture");
  const [title, setTitle] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  // An archived file's passages leave the topic coverage too.
  const refresh = () =>
    Promise.all(
      ["listMaterials", "getTopicCoverage"].map((id) =>
        queryClient.invalidateQueries({ queryKey: [{ _id: id }] }),
      ),
    );

  /** A picked or dropped file. A wrong one stays chosen, with the reason shown. */
  const choose = (f: File | undefined) => {
    setNotice("");
    setFile(f ?? null);
    setError(f ? (materialFileError(f) ?? "") : "");
  };

  const onUpload = async (e: React.FormEvent) => {
    e.preventDefault();
    const problem = file ? materialFileError(file) : "Choose a file.";
    if (problem || !file) return setError(problem ?? "");
    setError("");
    try {
      await upload.mutateAsync({
        path: { course_id: courseId },
        body: { file, kind, ...(title.trim() ? { title: title.trim() } : {}) },
      });
      setNotice(`Uploaded ${file.name}. Reading it now.`);
      setFile(null);
      setTitle("");
      await refresh();
    } catch (err) {
      setError(problemMessage(err, "Upload failed. Try again."));
    }
  };

  /** A change to one material, then a fresh list; failures show the server's words. */
  const act = async (work: Promise<unknown>, fallback: string) => {
    setError("");
    try {
      await work;
      await refresh();
    } catch (err) {
      setError(problemMessage(err, fallback));
    }
  };
  const change = (m: MaterialOut, body: MaterialPatch) =>
    act(
      update.mutateAsync({ path: { material_id: m.id }, body }),
      "Could not save the change.",
    );

  const list = materials.data ?? [];
  return (
    <Section
      id="materials"
      title="Materials"
      description="Slides, notes, assignments and past exams. They feed notes, flashcards and practice, and any deadlines in them show up under Deadlines for review."
    >
      <form
        onSubmit={(e) => void onUpload(e)}
        noValidate
        aria-label="Upload material"
        className="grid gap-3"
      >
        <FileDrop
          id="material-file"
          label="Material file"
          accept={ALLOWED.map((x) => `.${x}`).join(",")}
          hint="PDF, PPTX, DOCX, XLSX, CSV, web pages, images, Markdown, text or code, up to 50 MB"
          disabled={upload.isPending}
          onFile={choose}
        >
          {upload.isPending ? (
            `Uploading ${file?.name}...`
          ) : file ? (
            `${file.name}, ${mb(file.size)}`
          ) : (
            <DropPrompt what="a file" />
          )}
        </FileDrop>
        <div className="grid gap-3 sm:grid-cols-[12rem_minmax(0,1fr)_auto] sm:items-end">
          <div className="grid gap-1.5">
            <Label htmlFor="material-kind">Material kind</Label>
            <NativeSelect
              id="material-kind"
              className={cn("w-full", TAP_SELECT)}
              value={kind}
              onChange={(e) => setKind(e.target.value as MaterialKind)}
            >
              {Object.entries(KIND_LABEL).map(([value, label]) => (
                <NativeSelectOption key={value} value={value}>
                  {label}
                </NativeSelectOption>
              ))}
            </NativeSelect>
          </div>
          <div className="grid gap-1.5">
            <Label htmlFor="material-title">Title (optional)</Label>
            <Input
              id="material-title"
              className={TAP}
              value={title}
              maxLength={200}
              placeholder={file?.name ?? "The file name"}
              onChange={(e) => setTitle(e.target.value)}
            />
          </div>
          <Button type="submit" className={TAP} disabled={upload.isPending}>
            {upload.isPending ? "Uploading..." : "Upload"}
          </Button>
        </div>
        {error && (
          <p role="alert" className="text-destructive">
            {error}
          </p>
        )}
        <p aria-live="polite" className="sr-only">
          {notice}
        </p>
      </form>
      {materials.isError && <p role="alert">Could not load the materials.</p>}
      {materials.data && list.length === 0 && (
        <p className="text-muted-foreground">
          No materials yet. Start with this week's slides.
        </p>
      )}
      {list.length > 0 && (
        <div className="grid gap-2">
          <p aria-live="polite" className="text-muted-foreground">
            {tally(list)}
          </p>
          <ul className="divide-y rounded-lg border">
            {list.map((m) => (
              <MaterialRow
                key={m.id}
                m={m}
                busy={update.isPending}
                retrying={retry.isPending}
                archiving={archive.isPending}
                onChange={(body) => void change(m, body)}
                onRetry={() =>
                  void act(
                    retry.mutateAsync({ path: { material_id: m.id } }),
                    "Could not retry.",
                  )
                }
                onArchive={() =>
                  void act(
                    archive.mutateAsync({ path: { material_id: m.id } }),
                    "Could not archive the material.",
                  )
                }
              />
            ))}
          </ul>
        </div>
      )}
    </Section>
  );
}

function MaterialRow({
  m,
  busy,
  retrying,
  archiving,
  onChange,
  onRetry,
  onArchive,
}: {
  m: MaterialOut;
  busy: boolean;
  retrying: boolean;
  archiving: boolean;
  onChange: (body: MaterialPatch) => void;
  onRetry: () => void;
  onArchive: () => void;
}) {
  const StatusIcon = STATUS_ICON[m.status];
  return (
    <li className="grid gap-2 p-3 sm:grid-cols-[minmax(0,1fr)_auto] sm:items-center sm:gap-4">
      <div className="flex min-w-0 items-start gap-3">
        <FileIcon mime={m.mime} />
        <div className="grid min-w-0 flex-1 gap-0.5">
          <a
            href={`/api/materials/${m.id}/file`}
            target="_blank"
            rel="noopener noreferrer"
            className="w-fit rounded-sm font-medium wrap-anywhere underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50"
          >
            {m.title}
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
          <p className="text-xs text-muted-foreground">{size(m)}</p>
          {m.status === "failed" && (
            <p className="text-destructive">
              {FAILURE[m.error_code ?? ""] ?? FAILED}
            </p>
          )}
        </div>
        <Badge
          variant={m.status === "failed" ? "destructive" : "outline"}
          className={cn(
            "shrink-0",
            m.status === "indexed" && "text-emerald-700 dark:text-emerald-400",
          )}
        >
          <StatusIcon
            className={cn(
              m.status === "ingesting" && "motion-safe:animate-spin",
            )}
          />
          {STATUS_LABEL[m.status]}
        </Badge>
      </div>
      <div className="flex flex-wrap items-center gap-2 pl-8 sm:justify-end sm:pl-0">
        <NativeSelect
          aria-label={`Kind of ${m.title}`}
          className={TAP_SELECT}
          value={m.kind}
          disabled={busy}
          onChange={(e) => onChange({ kind: e.target.value as MaterialKind })}
        >
          {Object.entries(KIND_LABEL).map(([value, label]) => (
            <NativeSelectOption key={value} value={value}>
              {label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
        {m.assignment_status && (
          <NativeSelect
            aria-label={`Status of ${m.title}`}
            className={TAP_SELECT}
            value={m.assignment_status}
            disabled={busy}
            onChange={(e) =>
              onChange({
                assignment_status: e.target.value as AssignmentStatus,
              })
            }
          >
            <NativeSelectOption value="active">Active</NativeSelectOption>
            <NativeSelectOption value="submitted">Submitted</NativeSelectOption>
          </NativeSelect>
        )}
        {m.status === "failed" && (
          <Button
            variant="outline"
            className={TAP}
            aria-label={`Retry ${m.title}`}
            disabled={retrying}
            onClick={onRetry}
          >
            <RotateCcwIcon />
            Retry
          </Button>
        )}
        <ConfirmArchive
          name={m.title}
          disabled={archiving}
          className="ml-auto sm:ml-0"
          onConfirm={onArchive}
        >
          It leaves this list. Notes that cite it keep working. There is no undo
          yet.
        </ConfirmArchive>
      </div>
    </li>
  );
}
