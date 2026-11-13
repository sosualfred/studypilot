import type { ReactNode } from "react";
import type { LucideIcon } from "lucide-react";

/** Nothing to show yet: say what is missing and offer the next step. */
export function EmptyState({
  icon: Icon,
  title,
  description,
  action,
}: {
  icon?: LucideIcon;
  title: string;
  description?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-3 rounded-lg border border-dashed px-4 py-8 text-center">
      {Icon && (
        <span className="flex size-10 items-center justify-center rounded-full bg-muted">
          <Icon aria-hidden="true" className="size-5 text-muted-foreground" />
        </span>
      )}
      <div className="grid max-w-sm gap-1">
        <p className="font-medium text-balance">{title}</p>
        {description && (
          <p className="text-sm text-balance text-muted-foreground">
            {description}
          </p>
        )}
      </div>
      {action}
    </div>
  );
}
