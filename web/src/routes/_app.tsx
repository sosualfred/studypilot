import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  Link,
  Outlet,
  createFileRoute,
  redirect,
  useNavigate,
} from "@tanstack/react-router";
import {
  getMeOptions,
  logoutAllMutation,
  logoutMutation,
} from "@studypilot/api-client/react-query";
import { Button } from "@/components/ui/button";
import { isUnauthenticated, setCsrfToken } from "@/lib/api";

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

function Shell() {
  const { me } = Route.useRouteContext();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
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
    <div className="min-h-svh">
      <header className="flex flex-wrap items-center gap-4 border-b px-4 py-2">
        <span className="font-semibold">StudyPilot</span>
        <nav aria-label="Main" className="flex gap-3 text-sm">
          <Link
            to="/"
            activeOptions={{ exact: true }}
            className="[&.active]:font-semibold"
          >
            Home
          </Link>
          <Link to="/capture" className="[&.active]:font-semibold">
            Capture
          </Link>
          <Link to="/courses" className="[&.active]:font-semibold">
            Courses
          </Link>
          <Link to="/settings" className="[&.active]:font-semibold">
            Settings
          </Link>
        </nav>
        <span className="ml-auto text-sm text-muted-foreground">
          {me.user.email}
        </span>
        <Button variant="outline" size="sm" onClick={() => signOut.mutate({})}>
          Sign out
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => signOutAll.mutate({})}
        >
          Sign out everywhere
        </Button>
      </header>
      <main className="mx-auto max-w-2xl p-4">
        <Outlet />
      </main>
    </div>
  );
}
