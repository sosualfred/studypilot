import { useId, useState, type ReactNode } from "react";
import { UploadIcon } from "lucide-react";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/**
 * A drop zone over a native file input. Drag a file onto it, or click or tap anywhere in it to
 * pick one. The input stretches over the zone, so it keeps its label, focus and keyboard use.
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
