import {
  useEffect,
  useEffectEvent,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useMutation } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import {
  CameraIcon,
  FileTextIcon,
  FileUpIcon,
  ImageIcon,
  LoaderCircleIcon,
  UploadIcon,
  XIcon,
} from "lucide-react";
import { createCaptureMutation } from "@studypilot/api-client/react-query";
import { Button, buttonVariants } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { problemMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TAP, TAP_ICON } from "@/features/courses/touch";
import { MB, fileKind, validateFile, validateText } from "./validate";

const ACCEPT = "image/jpeg,image/png,image/webp,image/heic,application/pdf";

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

/** A photo, file or pasted text for one course. Opens the review once it is uploaded. */
export function CaptureForm({ courseId }: { courseId: string }) {
  const navigate = useNavigate();
  const mutation = useMutation(createCaptureMutation());
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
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

  // A screenshot pasted anywhere on the page while the form is open. Pastes into a text field stay text.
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
        body: { ...(file ? { file } : { text }), course_id: courseId },
        headers: { "idempotency-key": key.current },
      });
      key.current = null;
      await navigate({ to: "/capture/$id", params: { id: created.id } });
    } catch (err) {
      setError(problemMessage(err, "Upload failed. Try again."));
    }
  };

  return (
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
              JPEG, PNG, WebP, HEIC or PDF. Images up to 15 MB, PDFs up to 25
              MB.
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
        <Label htmlFor="capture-text">Or paste text</Label>
        <Textarea
          id="capture-text"
          rows={5}
          value={text}
          disabled={!!file}
          placeholder={
            file
              ? "Remove the file to paste text instead"
              : "An assignment page, an email or an announcement"
          }
          onChange={(e) => {
            touch();
            setText(e.target.value);
          }}
        />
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
  );
}
