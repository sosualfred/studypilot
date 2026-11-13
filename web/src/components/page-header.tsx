import type { ReactNode } from "react";

/** For the "back to" link that PageHeader takes in `back`. */
export const BACK_LINK =
  "-ml-1 inline-flex min-h-10 w-fit items-center gap-1 rounded-md px-1 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8";

/** The page's h1 and a one-line description, with actions that wrap below it on phones. */
export function PageHeader({
  back,
  title,
  description,
  actions,
}: {
  /** A link to the parent page, styled with `BACK_LINK`, above the title. */
  back?: ReactNode;
  title: string;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="grid gap-1">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4">
        <div className="grid min-w-0 gap-1">
          <h1 className="text-2xl font-semibold tracking-tight text-balance wrap-break-word">
            {title}
          </h1>
          {description && (
            <p className="text-sm text-pretty text-muted-foreground">
              {description}
            </p>
          )}
        </div>
        {actions && (
          <div className="flex flex-wrap items-end gap-2">{actions}</div>
        )}
      </div>
    </div>
  );
}
