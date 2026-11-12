import { createFileRoute } from "@tanstack/react-router";
import { OutlineReviewPage } from "@/features/courses/outline";

export const Route = createFileRoute("/_app/outlines/$id")({
  component: Page,
});

function Page() {
  const { id } = Route.useParams();
  return <OutlineReviewPage id={id} />;
}
