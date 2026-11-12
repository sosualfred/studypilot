import { CheckIcon, LoaderCircleIcon } from "lucide-react";
import { cn } from "@/lib/utils";

const STEPS = ["Uploaded", "Reading", "Ready to review"];

/**
 * While the AI reads a capture or an outline: what is happening, in a live region, and where it
 * is in three steps. The server does the work, so leaving the page is fine.
 */
export function ExtractionProgress({
  title,
  note = "You can leave this page. It keeps going.",
}: {
  title: string;
  note?: string;
}) {
  return (
    <div className="grid gap-4 rounded-xl bg-card p-4 text-sm ring-1 ring-foreground/10 sm:p-6">
      <div aria-live="polite" className="flex items-start gap-3">
        <LoaderCircleIcon className="mt-0.5 size-5 shrink-0 text-muted-foreground motion-safe:animate-spin" />
        <div className="grid gap-1">
          <p className="font-medium">{title}</p>
          <p className="text-muted-foreground">{note}</p>
        </div>
      </div>
      <ol className="grid gap-2 sm:grid-cols-3">
        {STEPS.map((step, i) => (
          <li
            key={step}
            aria-current={i === 1 ? "step" : undefined}
            className={cn(
              "flex items-center gap-2 rounded-lg border px-3 py-2",
              i === 1 && "border-primary/40 bg-muted font-medium",
              i === 2 && "text-muted-foreground",
            )}
          >
            <span
              className={cn(
                "grid size-5 shrink-0 place-items-center rounded-full border text-xs",
                i === 0 && "border-primary bg-primary text-primary-foreground",
              )}
            >
              {i === 0 ? (
                <CheckIcon className="size-3" />
              ) : i === 1 ? (
                <LoaderCircleIcon className="size-3 motion-safe:animate-spin" />
              ) : (
                i + 1
              )}
            </span>
            {step}
            {i === 0 && <span className="sr-only">, done</span>}
          </li>
        ))}
      </ol>
    </div>
  );
}
