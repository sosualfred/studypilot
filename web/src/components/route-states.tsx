import {
  Link,
  useRouter,
  type ErrorComponentProps,
} from "@tanstack/react-router";
import { CompassIcon } from "lucide-react";
import { EmptyState } from "@/components/empty-state";
import { InlineError } from "@/components/inline-error";
import { Button } from "@/components/ui/button";

// Both can stand alone (an unknown URL, or a failed sign-in check) or sit inside the shell.
const LAYOUT = "mx-auto grid min-h-[60svh] max-w-lg content-center px-4 py-10";

/** A page that failed to load or crashed: the server's message and a Retry that reloads it. */
export function RouteError({ error, reset }: ErrorComponentProps) {
  const router = useRouter();
  return (
    <div className={LAYOUT}>
      <InlineError
        title="This page could not load."
        error={error}
        onRetry={() => {
          reset();
          return router.invalidate();
        }}
      />
    </div>
  );
}

/** A URL that matches no page. */
export function NotFound() {
  return (
    <div className={LAYOUT}>
      <EmptyState
        icon={CompassIcon}
        title="Page not found"
        description="The link may be old or mistyped."
        action={
          <Button asChild variant="outline">
            <Link to="/">Go to Home</Link>
          </Button>
        }
      />
    </div>
  );
}
