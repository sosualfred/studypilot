import { Skeleton } from "@/components/ui/skeleton";

/** Placeholder rows while content loads. Screen readers hear `label` instead. */
export function LoadingSkeleton({
  rows = 3,
  label = "Loading",
}: {
  rows?: number;
  label?: string;
}) {
  return (
    <div role="status" className="grid gap-5">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div key={i} aria-hidden="true" className="grid gap-2">
          <Skeleton className="h-4 w-3/5 bg-foreground/10" />
          <Skeleton className="h-3 w-2/5 bg-foreground/10" />
        </div>
      ))}
    </div>
  );
}
