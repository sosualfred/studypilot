import { createFileRoute } from "@tanstack/react-router";
import { GradingPage } from "@/features/courses/grading-page";

export const Route = createFileRoute("/_app/courses_/$id")({
  component: Page,
});

function Page() {
  const { id } = Route.useParams();
  return <GradingPage id={id} />;
}
