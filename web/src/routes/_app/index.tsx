import { createFileRoute } from "@tanstack/react-router";

export const Route = createFileRoute("/_app/")({ component: Home });

function Home() {
  return (
    <>
      <h1 className="text-xl font-semibold">Home</h1>
      <p className="mt-2 text-muted-foreground">
        Upcoming deadlines appear here after you confirm a capture.
      </p>
    </>
  );
}
