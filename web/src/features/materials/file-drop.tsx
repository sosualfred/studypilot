import { useId, useState, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";
import { UploadIcon } from "lucide-react";
import { fetchLink } from "@studypilot/api-client";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { problemMessage } from "@/lib/api";
import { cn } from "@/lib/utils";
import { TAP } from "@/features/courses/touch";

/**
 * A drop zone over a native file input. Drag a file onto it, or click or tap anywhere in it to
 * pick one. The input stretches over the zone, so it keeps its label, focus and keyboard use.
 * A link pasted below it counts as a chosen file once the server has fetched it.
 */
export function FileDrop({
  id,
  label,
  accept,
  hint,
  disabled,
  onFile,
  children,
}: {
  id: string;
  label: string;
  accept?: string;
  hint?: ReactNode;
  disabled?: boolean;
  onFile: (file: File | undefined) => void;
  /** What the zone says: a prompt, the chosen file or the upload's progress. */
  children: ReactNode;
}) {
  const hintId = useId();
  const [over, setOver] = useState(false);
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setOver(!disabled);
        }}
        onDragLeave={(e) => {
          if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
            setOver(false);
          }
        }}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          if (!disabled) onFile(e.dataTransfer.files[0]);
        }}
        className={cn(
          "relative grid justify-items-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center transition-colors hover:bg-muted/50 has-[input:focus-visible]:border-ring has-[input:focus-visible]:ring-3 has-[input:focus-visible]:ring-ring/50",
          over && "border-primary bg-muted",
          disabled && "opacity-60",
        )}
      >
        <UploadIcon className="mb-1 size-5 text-muted-foreground" />
        <p aria-live="polite" className="font-medium wrap-anywhere">
          {children}
        </p>
        {hint && (
          <p id={hintId} className="text-xs text-muted-foreground">
            {hint}
          </p>
        )}
        <input
          id={id}
          type="file"
          accept={accept}
          disabled={disabled}
          aria-describedby={hint ? hintId : undefined}
          className="absolute inset-0 size-full cursor-pointer opacity-0 disabled:cursor-not-allowed"
          onChange={(e) => {
            onFile(e.target.files?.[0]);
            // Cleared, so choosing the same file again still counts as a change.
            e.target.value = "";
          }}
        />
      </div>
      <LinkField id={`${id}-link`} disabled={disabled} onFile={onFile} />
    </div>
  );
}

/** The file's name from `attachment; filename*=UTF-8''...`, as links:fetch sends it. */
function attachmentName(response: Response) {
  const header = response.headers.get("content-disposition") ?? "";
  const encoded = /filename\*=UTF-8''([^;]+)/i.exec(header)?.[1];
  return encoded ? decodeURIComponent(encoded) : "download";
}

/**
 * A link to a file, such as Moodle's. The browser may not read another site's file, so the
 * server fetches it. Pasting a link fetches it at once; Enter or the button after typing one.
 */
function LinkField({
  id,
  disabled,
  onFile,
}: {
  id: string;
  disabled?: boolean;
  onFile: (file: File) => void;
}) {
  const [url, setUrl] = useState("");
  const [error, setError] = useState("");
  const get = useMutation({
    mutationFn: async (link: string) => {
      const { data, response } = await fetchLink({
        body: { url: link },
        parseAs: "blob",
        throwOnError: true,
      });
      return new File([data], attachmentName(response), { type: data.type });
    },
  });
  const submit = async (link: string) => {
    if (!link.trim()) return setError("Paste a link to a file.");
    setError("");
    try {
      onFile(await get.mutateAsync(link.trim()));
      setUrl("");
    } catch (e) {
      setError(problemMessage(e, "Could not get the file. Try again."));
    }
  };
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>Or paste a link</Label>
      <div className="flex gap-2">
        <Input
          id={id}
          type="url"
          inputMode="url"
          autoComplete="off"
          placeholder="https://"
          className={TAP}
          value={url}
          disabled={disabled}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? `${id}-error` : undefined}
          onChange={(e) => setUrl(e.target.value)}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault(); // not the surrounding form's submit
            void submit(url);
          }}
          onPaste={(e) => {
            const pasted = e.clipboardData.getData("text").trim();
            if (!/^https?:\/\/\S+$/i.test(pasted)) return;
            e.preventDefault();
            setUrl(pasted);
            void submit(pasted);
          }}
        />
        <Button
          type="button"
          variant="outline"
          className={TAP}
          disabled={disabled || get.isPending}
          onClick={() => void submit(url)}
        >
          {get.isPending ? "Getting..." : "Get file"}
        </Button>
      </div>
      {error && (
        <p id={`${id}-error`} role="alert" className="text-destructive">
          {error}
        </p>
      )}
    </div>
  );
}

/** The prompt inside a FileDrop: drag and drop with a mouse, tap on a touch screen. */
export function DropPrompt({ what }: { what: string }) {
  return (
    <>
      <span className="pointer-coarse:hidden">
        Drop {what} here, or click to choose
      </span>
      <span className="hidden pointer-coarse:inline">Tap to choose {what}</span>
    </>
  );
}
