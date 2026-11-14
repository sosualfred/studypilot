import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Outlet,
  createFileRoute,
  redirect,
  useNavigate,
} from "@tanstack/react-router";
import { toast } from "sonner";
import {
  getDueCardsOptions,
  getMeOptions,
  logoutAllMutation,
  logoutMutation,
} from "@studypilot/api-client/react-query";
import { AppShell } from "@/components/app-shell";
import { isUnauthenticated, setCsrfToken } from "@/lib/api";
import { navItemFor, pageTitle } from "@/lib/nav";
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
  // "Plan · StudyPilot", from the nav area of the deepest match. A page may set its own `head`.
  head: ({ matches }) => ({
    meta: [
      { title: pageTitle(navItemFor(matches.at(-1)?.pathname ?? "/")?.label) },
    ],
  }),
  component: Shell,
});

function Shell() {
  const { me } = Route.useRouteContext();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  useDomainEvents();
  // Counts only; SSE CardsCreated and CardReviewed refresh it.
  const due = useQuery(getDueCardsOptions({ query: { limit: 0 } }));
  const done = () => {
    setCsrfToken(null);
    queryClient.clear();
    void navigate({
      to: "/login",
      search: { next: undefined, error: undefined },
    });
  };
  const failed = () => toast.error("Could not sign out. Try again.");
  const signOut = useMutation({
    ...logoutMutation(),
    onSuccess: done,
    onError: failed,
  });
  const signOutAll = useMutation({
    ...logoutAllMutation(),
    onSuccess: done,
    onError: failed,
  });
  return (
    <AppShell
      email={me.user.email}
      due={due.data?.due_count}
      onSignOut={() => signOut.mutate({})}
      onSignOutAll={() => signOutAll.mutate({})}
    >
      <Outlet />
    </AppShell>
  );
}
