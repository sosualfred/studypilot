/** Only allow same-origin relative paths for post-login redirects. */
export function safeNext(next: string | undefined): string {
  if (
    next &&
    next.startsWith("/") &&
    !next.startsWith("//") &&
    !next.includes("\\")
  ) {
    return next;
  }
  return "/";
}
