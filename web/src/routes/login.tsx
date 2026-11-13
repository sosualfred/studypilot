import { createFileRoute } from "@tanstack/react-router";
import { CircleAlertIcon, GraduationCapIcon } from "lucide-react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { APP_NAME, pageTitle } from "@/lib/nav";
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
    <main className="flex min-h-svh items-center justify-center bg-muted/40 p-4">
      <div className="grid w-full max-w-sm gap-6">
        <div className="grid justify-items-center gap-3 text-center">
          <span className="flex size-12 items-center justify-center rounded-xl bg-primary text-primary-foreground">
            <GraduationCapIcon aria-hidden="true" className="size-6" />
          </span>
          <div className="grid gap-1">
            <h1 className="text-2xl font-semibold tracking-tight">
              {APP_NAME}
            </h1>
            <p className="text-sm text-balance text-muted-foreground">
              Deadlines, a term plan and practice for your courses, in one
              place.
            </p>
          </div>
        </div>
        <Card>
          <CardContent className="grid gap-4">
            {error && (
              <Alert variant="destructive">
                <CircleAlertIcon aria-hidden="true" />
                <AlertDescription>
                  {MESSAGES[error] ?? MESSAGES.failed}
                </AlertDescription>
              </Alert>
            )}
            <Button asChild variant="outline" size="lg" className="w-full">
              <a href={href}>
                <GoogleMark />
                Sign in with Google
              </a>
            </Button>
            {/* Sign-in asks for openid, email and profile; calendar scopes come later (AUTH_SECURITY.md). */}
            <p className="text-center text-xs text-balance text-muted-foreground">
              Signing in shares only your name, email and profile picture.
              Calendar access is a separate step.
            </p>
          </CardContent>
        </Card>
      </div>
    </main>
  );
}

/** Google's "G", as its sign-in buttons show it. */
function GoogleMark() {
  return (
    <svg aria-hidden="true" viewBox="0 0 24 24" className="size-4">
      <path
        fill="#4285F4"
        d="M23.52 12.27c0-.85-.08-1.67-.22-2.45H12v4.64h6.46a5.52 5.52 0 0 1-2.4 3.62v3h3.88c2.27-2.09 3.58-5.17 3.58-8.81z"
      />
      <path
        fill="#34A853"
        d="M12 24c3.24 0 5.96-1.07 7.94-2.92l-3.88-3c-1.07.72-2.45 1.15-4.06 1.15-3.12 0-5.77-2.11-6.71-4.95H1.28v3.1A12 12 0 0 0 12 24z"
      />
      <path
        fill="#FBBC05"
        d="M5.29 14.28a7.2 7.2 0 0 1 0-4.56v-3.1H1.28a12 12 0 0 0 0 10.76l4.01-3.1z"
      />
      <path
        fill="#EA4335"
        d="M12 4.77c1.76 0 3.34.61 4.59 1.8l3.44-3.44A11.97 11.97 0 0 0 12 0 12 12 0 0 0 1.28 6.62l4.01 3.1C6.23 6.88 8.88 4.77 12 4.77z"
      />
    </svg>
  );
}
