import { createFileRoute } from "@tanstack/react-router";
import { Button } from "@/components/ui/button";
import { pageTitle } from "@/lib/nav";
import { safeNext } from "@/lib/next";

export const Route = createFileRoute("/login")({
  validateSearch: (s: Record<string, unknown>) => ({
    next: typeof s.next === "string" ? s.next : undefined,
    error: typeof s.error === "string" ? s.error : undefined,
  }),
  head: () => ({ meta: [{ title: pageTitle("Sign in") }] }),
  component: Login,
});

const MESSAGES: Record<string, string> = {
  failed: "Sign-in failed. Try again.",
  not_allowed: "This Google account is not allowed.",
};

function Login() {
  const { next, error } = Route.useSearch();
  const href = `/api/auth/google/login?next=${encodeURIComponent(safeNext(next))}`;
  return (
    <main className="mx-auto flex min-h-svh max-w-sm flex-col justify-center gap-4 p-4">
      <h1 className="text-xl font-semibold">StudyPilot</h1>
      {error && (
        <p role="alert" className="text-sm text-destructive">
          {MESSAGES[error] ?? MESSAGES.failed}
        </p>
      )}
      <Button asChild>
        <a href={href}>Sign in with Google</a>
      </Button>
    </main>
  );
}
