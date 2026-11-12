import type { ReactNode } from "react";

/*
 * Local stand-ins for the shared page header and empty state that the app shell work adds.
 * The courses, outline and capture pages use these; swap the imports once that work merges.
 */

/** For the "back to" link that PageHeader takes in `back`. */
export const BACK_LINK =
  "-ml-1 inline-flex min-h-10 w-fit items-center gap-1 rounded-md px-1 text-sm text-muted-foreground outline-none hover:text-foreground focus-visible:ring-3 focus-visible:ring-ring/50 sm:min-h-8";

export function PageHeader({
  back,
  title,
  description,
  actions,
}: {
  back?: ReactNode;
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <div className="grid gap-1">
      {back}
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
        <div className="grid min-w-0 gap-1">
          <h1 className="text-2xl font-semibold tracking-tight wrap-break-word">
            {title}
          </h1>
          {description && (
            <p className="text-sm text-muted-foreground">{description}</p>
          )}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  children,
}: {
  icon: ReactNode;
  title: string;
  children?: ReactNode;
}) {
  return (
    <div className="grid justify-items-center gap-3 rounded-xl border border-dashed px-4 py-8 text-center">
      <div className="grid size-11 place-items-center rounded-full bg-muted text-muted-foreground [&_svg]:size-5">
        {icon}
      </div>
      <div className="grid gap-1">
        <p className="font-medium">{title}</p>
        {children && (
          <div className="max-w-sm text-sm text-muted-foreground">
            {children}
          </div>
        )}
      </div>
    </div>
  );
}
