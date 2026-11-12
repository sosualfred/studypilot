import type { QueryClient } from "@tanstack/react-query";
import {
  HeadContent,
  Outlet,
  createRootRouteWithContext,
} from "@tanstack/react-router";
import { pageTitle } from "@/lib/nav";

export const Route = createRootRouteWithContext<{ queryClient: QueryClient }>()(
  {
    head: () => ({ meta: [{ title: pageTitle() }] }),
    component: Root,
  },
);

function Root() {
  return (
    <>
      {/* React hoists the route's <title> into <head>; the deepest route's title wins. */}
      <HeadContent />
      <Outlet />
    </>
  );
}
