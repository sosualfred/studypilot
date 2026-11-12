import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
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

// API.md 9; the server checks the contents too.
const ALLOWED = [
  "pdf",
  "pptx",
  "docx",
  "md",
  "txt",
  "java",
  "py",
  "ts",
  "js",
  "c",
  "cpp",
];
const MACROS = ["docm", "pptm", "dotm", "potm", "ppsm"];
const MAX_BYTES = 50 * 1024 * 1024;

/** An error message, or null when the file can be uploaded. */
function materialFileError(file: File): string | null {
  const ext = file.name.split(".").pop()?.toLowerCase() ?? "";
  if (MACROS.includes(ext)) {
    return "Files with macros are not accepted. Save it as .docx or .pptx.";
  }
  if (!file.name.includes(".") || !ALLOWED.includes(ext)) {
    return "Upload a PDF, PPTX, DOCX, Markdown, text or code file (.java, .py, .ts, .js, .c, .cpp).";
  }
  if (file.size > MAX_BYTES) return "Materials can be up to 50 MB.";
  return null;
}

const size = (m: MaterialOut) =>
  [
    m.page_count !== null &&
      `${m.page_count} ${m.mime.includes("presentation") ? "slides" : "pages"}`,
    `${(m.size_bytes / 1024 / 1024).toFixed(1)} MB`,
  ]
    .filter(Boolean)
    .join(", ");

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
  const refresh = () =>
    queryClient.invalidateQueries({ queryKey: [{ _id: "listMaterials" }] });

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
      setFile(null);
      setTitle("");
      (e.target as HTMLFormElement).reset();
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

  return (
    <section aria-labelledby="materials" className="mb-8">
      <h2 id="materials" className="mb-1 font-medium">
        Materials
      </h2>
      <p className="mb-2 text-sm text-muted-foreground">
        Slides, notes, assignments and past exams for notes, flashcards and
        practice. PDF, PPTX, DOCX, Markdown, text or code, up to 50 MB.
      </p>
      <form
        onSubmit={(e) => void onUpload(e)}
        noValidate
        aria-label="Upload material"
        className="flex flex-wrap items-end gap-2"
      >
        <div className="grid gap-1">
          <Label htmlFor="material-file">Material file</Label>
          <Input
            id="material-file"
            type="file"
            accept={ALLOWED.map((x) => `.${x}`).join(",")}
            onChange={(e) => {
              setError("");
              setFile(e.target.files?.[0] ?? null);
            }}
          />
        </div>
        <div className="grid gap-1">
          <Label htmlFor="material-kind">Material kind</Label>
          <NativeSelect
            id="material-kind"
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
        <div className="grid gap-1">
          <Label htmlFor="material-title">Title (optional)</Label>
          <Input
            id="material-title"
            value={title}
            maxLength={200}
            onChange={(e) => setTitle(e.target.value)}
          />
        </div>
        <Button type="submit" disabled={upload.isPending}>
          {upload.isPending ? "Uploading..." : "Upload"}
        </Button>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-sm text-destructive">
          {error}
        </p>
      )}
      {materials.isError && (
        <p role="alert" className="mt-2 text-sm">
          Could not load the materials.
        </p>
      )}
      {materials.data && materials.data.length > 0 && (
        <ul className="mt-3 grid gap-2">
          {materials.data.map((m) => (
            <li
              key={m.id}
              className="flex flex-wrap items-center gap-2 rounded-lg border p-2 text-sm"
            >
              <span className="mr-auto">
                <span className="font-medium">{m.title}</span>{" "}
                <span className="text-muted-foreground">{size(m)}</span>
              </span>
              <Badge
                variant={m.status === "failed" ? "destructive" : "outline"}
              >
                {STATUS_LABEL[m.status]}
              </Badge>
              <NativeSelect
                aria-label={`Kind of ${m.title}`}
                value={m.kind}
                disabled={update.isPending}
                onChange={(e) =>
                  void change(m, { kind: e.target.value as MaterialKind })
                }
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
                  value={m.assignment_status}
                  disabled={update.isPending}
                  onChange={(e) =>
                    void change(m, {
                      assignment_status: e.target.value as AssignmentStatus,
                    })
                  }
                >
                  <NativeSelectOption value="active">Active</NativeSelectOption>
                  <NativeSelectOption value="submitted">
                    Submitted
                  </NativeSelectOption>
                </NativeSelect>
              )}
              <a
                href={`/api/materials/${m.id}/file`}
                target="_blank"
                rel="noopener noreferrer"
                className="underline-offset-4 hover:underline"
              >
                Open
              </a>
              {m.status === "failed" && (
                <Button
                  variant="outline"
                  size="sm"
                  aria-label={`Retry ${m.title}`}
                  disabled={retry.isPending}
                  onClick={() =>
                    void act(
                      retry.mutateAsync({ path: { material_id: m.id } }),
                      "Could not retry.",
                    )
                  }
                >
                  Retry
                </Button>
              )}
              {/* ponytail: one click archives; the file stays, but the UI has no unarchive yet */}
              <Button
                variant="outline"
                size="sm"
                aria-label={`Archive ${m.title}`}
                disabled={archive.isPending}
                onClick={() =>
                  void act(
                    archive.mutateAsync({ path: { material_id: m.id } }),
                    "Could not archive the material.",
                  )
                }
              >
                Archive
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
