import type { MouseEvent, ReactNode } from "react";
import { Link, useRouterState } from "@tanstack/react-router";
import { EllipsisIcon, GraduationCapIcon, LogOutIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Toaster } from "@/components/ui/sonner";
import { APP_NAME, NAV, navItemFor, type NavItem } from "@/lib/nav";
import { cn } from "@/lib/utils";

type Account = {
  email: string;
  onSignOut: () => void;
  onSignOutAll: () => void;
};

/** Cards due, shown on the Review item. */
type Counts = { due?: number };

// The current area also carries a bar on the sidebar's edge, so it does not rely on color.
const SIDEBAR_LINK =
  "relative flex h-9 items-center gap-2.5 rounded-md px-2.5 text-sm text-sidebar-foreground/75 transition-colors hover:bg-sidebar-accent hover:text-sidebar-accent-foreground aria-[current=page]:bg-sidebar-accent aria-[current=page]:font-medium aria-[current=page]:text-sidebar-accent-foreground aria-[current=page]:before:absolute aria-[current=page]:before:inset-y-1.5 aria-[current=page]:before:-left-3 aria-[current=page]:before:w-1 aria-[current=page]:before:rounded-r-full aria-[current=page]:before:bg-sidebar-primary";

// A tab is 56px tall. The current one gets a pill behind its icon and full-contrast text.
const TAB =
  "group flex h-14 w-full flex-col items-center justify-center gap-1 text-[0.6875rem] leading-none font-medium text-muted-foreground transition-colors focus-visible:-outline-offset-4 aria-[current=page]:text-foreground data-[active=true]:text-foreground";
const PILL =
  "flex h-7 w-14 items-center justify-center rounded-full transition-colors group-hover:bg-accent group-aria-[current=page]:bg-primary/10 group-data-[active=true]:bg-primary/10";

const current = (item: NavItem, here: NavItem | undefined) =>
  item === here ? ("page" as const) : undefined;

/** The due count on the Review item: a badge, and ", 3 cards due" after its label. */
function DueBadge({
  item,
  due,
  className,
}: Counts & { item: NavItem; className: string }) {
  if (item.to !== "/review" || !due) return null;
  return (
    <span aria-hidden="true" className={className}>
      {due > 99 ? "99+" : due}
    </span>
  );
}

function DueText({ item, due }: Counts & { item: NavItem }) {
  if (item.to !== "/review" || !due) return null;
  return (
    <span className="sr-only">
      , {due === 1 ? "1 card" : `${due} cards`} due
    </span>
  );
}

/** The signed-in layout: a sidebar from md up, a bottom tab bar on phones, and a skip link. */
export function AppShell({
  children,
  due,
  ...account
}: Account & Counts & { children: ReactNode }) {
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const here = navItemFor(pathname);
  const skip = (e: MouseEvent) => {
    e.preventDefault();
    document.getElementById("main")?.focus();
  };
  return (
    <div className="min-h-svh md:grid md:grid-cols-[14rem_minmax(0,1fr)]">
      <a
        href="#main"
        onClick={skip}
        className="sr-only rounded-md bg-background px-3 py-2 text-sm font-medium shadow-md ring-1 ring-border focus:not-sr-only focus:fixed focus:top-3 focus:left-3 focus:z-50"
      >
        Skip to content
      </a>
      <Sidebar here={here} due={due} {...account} />
      <main
        id="main"
        tabIndex={-1}
        className="min-w-0 px-4 pt-6 pb-[calc(5.5rem_+_env(safe-area-inset-bottom))] outline-none md:p-8"
      >
        <div className="mx-auto max-w-5xl">{children}</div>
      </main>
      <TabBar here={here} due={due} {...account} />
      <Toaster
        position="bottom-right"
        offset={{ bottom: "var(--toast-bottom)" }}
        mobileOffset={{ bottom: "var(--toast-bottom)" }}
      />
    </div>
  );
}

function Sidebar({
  here,
  due,
  email,
  onSignOut,
  onSignOutAll,
}: Account & Counts & { here: NavItem | undefined }) {
  return (
    <aside className="hidden border-r bg-sidebar p-3 text-sidebar-foreground md:sticky md:top-0 md:flex md:h-svh md:flex-col md:gap-6">
      <div className="flex items-center gap-2 px-2.5 pt-1 font-semibold">
        <span className="flex size-7 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <GraduationCapIcon aria-hidden="true" className="size-4" />
        </span>
        {APP_NAME}
      </div>
      <nav aria-label="Main">
        <ul className="grid gap-0.5">
          {NAV.map((item) => (
            <li key={item.to}>
              <Link
                to={item.to}
                activeOptions={{ exact: item.to === "/" }}
                aria-current={current(item, here)}
                className={SIDEBAR_LINK}
              >
                <item.icon aria-hidden="true" className="size-4" />
                {item.label}
                <DueText item={item} due={due} />
                <DueBadge
                  item={item}
                  due={due}
                  className="ml-auto rounded-full bg-primary px-1.5 text-xs leading-5 font-medium text-primary-foreground tabular-nums"
                />
              </Link>
            </li>
          ))}
        </ul>
      </nav>
      <div className="mt-auto grid gap-0.5 border-t pt-3">
        <p
          className="truncate px-2.5 pb-1 text-xs text-muted-foreground"
          title={email}
        >
          {email}
        </p>
        <Button
          variant="ghost"
          size="sm"
          className="justify-start"
          onClick={onSignOut}
        >
          <LogOutIcon aria-hidden="true" />
          Sign out
        </Button>
        <Button
          variant="ghost"
          size="sm"
          className="justify-start"
          onClick={onSignOutAll}
        >
          Sign out everywhere
        </Button>
      </div>
    </aside>
  );
}

function TabBar({
  here,
  due,
  email,
  onSignOut,
  onSignOutAll,
}: Account & Counts & { here: NavItem | undefined }) {
  const tabs = NAV.filter((item) => item.tab);
  const more = NAV.filter((item) => !item.tab);
  const inMore = here !== undefined && !here.tab;
  return (
    <nav
      aria-label="Main"
      className="fixed inset-x-0 bottom-0 z-40 border-t bg-background/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md md:hidden"
    >
      {/* Four tabs and More. */}
      <ul className="mx-auto grid max-w-lg grid-cols-5">
        {tabs.map((item) => (
          <li key={item.to}>
            <Link
              to={item.to}
              activeOptions={{ exact: item.to === "/" }}
              aria-current={current(item, here)}
              className={TAB}
            >
              <span className={cn(PILL, "relative")}>
                <item.icon aria-hidden="true" className="size-5" />
                <DueBadge
                  item={item}
                  due={due}
                  className="absolute -top-1 right-1 min-w-4 rounded-full bg-primary px-1 text-[0.625rem] leading-4 font-semibold text-primary-foreground tabular-nums"
                />
              </span>
              {item.label}
              <DueText item={item} due={due} />
            </Link>
          </li>
        ))}
        <li>
          <DropdownMenu>
            <DropdownMenuTrigger className={TAB} data-active={inMore}>
              <span className={PILL}>
                <EllipsisIcon aria-hidden="true" className="size-5" />
              </span>
              More
            </DropdownMenuTrigger>
            <DropdownMenuContent side="top" align="end" className="w-60">
              <DropdownMenuLabel className="truncate font-normal text-muted-foreground">
                {email}
              </DropdownMenuLabel>
              <DropdownMenuSeparator />
              {more.map((item) => (
                <DropdownMenuItem key={item.to} asChild className="min-h-10">
                  <Link to={item.to} aria-current={current(item, here)}>
                    <item.icon aria-hidden="true" />
                    {item.label}
                  </Link>
                </DropdownMenuItem>
              ))}
              <DropdownMenuSeparator />
              <DropdownMenuItem className="min-h-10" onSelect={onSignOut}>
                <LogOutIcon aria-hidden="true" />
                Sign out
              </DropdownMenuItem>
              <DropdownMenuItem className="min-h-10" onSelect={onSignOutAll}>
                Sign out everywhere
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </li>
      </ul>
    </nav>
  );
}
