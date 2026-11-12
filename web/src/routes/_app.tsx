import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  Outlet,
  createFileRoute,
  redirect,
  useNavigate,
} from "@tanstack/react-router";
import {
  BookOpenIcon,
  CalendarRangeIcon,
  CameraIcon,
  GaugeIcon,
  HouseIcon,
  SettingsIcon,
} from "lucide-react";
import {
  getMeOptions,
  logoutAllMutation,
  logoutMutation,
} from "@studypilot/api-client/react-query";
import { Button } from "@/components/ui/button";
import { Toaster } from "@/components/ui/sonner";
import { isUnauthenticated, setCsrfToken } from "@/lib/api";
import { useDomainEvents } from "@/lib/sse";

export const Route = createFileRoute("/_app")({
  beforeLoad: async ({ context, location }) => {
    try {
      const me = await context.queryClient.ensureQueryData(getMeOptions());
      return { me };
    } catch (error) {
      if (isUnauthenticated(error)) {
        throw redirect({
          to: "/login",
          search: { next: location.href, error: undefined },
        });
      }
      throw error;
    }
  },
  component: Shell,
});

const NAV = [
  { to: "/", label: "Home", icon: HouseIcon },
  { to: "/capture", label: "Capture", icon: CameraIcon },
  { to: "/plan", label: "Plan", icon: CalendarRangeIcon },
  { to: "/courses", label: "Courses", icon: BookOpenIcon },
  { to: "/usage", label: "Usage", icon: GaugeIcon },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
] as const;

function Shell() {
  const { me } = Route.useRouteContext();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  useDomainEvents();
  const done = () => {
    setCsrfToken(null);
    queryClient.clear();
    void navigate({
      to: "/login",
      search: { next: undefined, error: undefined },
    });
  };
  const signOut = useMutation({ ...logoutMutation(), onSuccess: done });
  const signOutAll = useMutation({ ...logoutAllMutation(), onSuccess: done });
  return (
    <div className="min-h-svh md:grid md:grid-cols-[13rem_minmax(0,1fr)]">
      <aside className="flex flex-wrap items-center gap-2 border-b bg-sidebar p-3 text-sidebar-foreground md:sticky md:top-0 md:h-svh md:flex-col md:flex-nowrap md:items-stretch md:border-r md:border-b-0">
        <Link to="/" className="mr-auto px-2 py-1 font-semibold md:mr-0">
          StudyPilot
        </Link>
        <div className="flex items-center gap-1 md:order-last md:mt-auto md:flex-col md:items-stretch">
          <span className="hidden truncate px-2 py-1 text-xs text-muted-foreground md:block">
            {me.user.email}
          </span>
          <Button
            variant="ghost"
            size="sm"
            className="md:justify-start"
            onClick={() => signOut.mutate({})}
          >
            Sign out
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="md:justify-start"
            onClick={() => signOutAll.mutate({})}
          >
            Sign out everywhere
          </Button>
        </div>
        <nav
          aria-label="Main"
          className="order-last flex w-full gap-1 overflow-x-auto md:order-none md:flex-col"
        >
          {NAV.map(({ to, label, icon: Icon }) => (
            <Link
              key={to}
              to={to}
              activeOptions={{ exact: to === "/" }}
              className="flex shrink-0 items-center gap-2 rounded-md px-2 py-1.5 text-sm text-sidebar-foreground/80 hover:bg-sidebar-accent hover:text-sidebar-accent-foreground [&.active]:bg-sidebar-accent [&.active]:font-medium [&.active]:text-sidebar-accent-foreground"
            >
              <Icon className="size-4" />
              {label}
            </Link>
          ))}
        </nav>
      </aside>
      <main className="p-4 md:p-8">
        <div className="mx-auto max-w-5xl">
          <Outlet />
        </div>
      </main>
      <Toaster position="bottom-right" />
    </div>
  );
}
