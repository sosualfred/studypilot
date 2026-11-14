import { createFileRoute } from "@tanstack/react-router";
import { ReviewPage } from "@/features/learning/review-page";

export const Route = createFileRoute("/_app/review")({
  validateSearch: (s: Record<string, unknown>) => ({
    course: typeof s.course === "string" ? s.course : undefined,
  }),
  component: Page,
});

function Page() {
  const { course } = Route.useSearch();
  return <ReviewPage courseId={course} />;
}
