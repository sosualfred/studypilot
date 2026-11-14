import { createFileRoute } from "@tanstack/react-router";
import { CourseNotesPage } from "@/features/materials/course-notes";

export const Route = createFileRoute("/_app/courses_/$id_/notes")({
  validateSearch: (s: Record<string, unknown>) => ({
    topic: typeof s.topic === "string" ? s.topic : undefined,
  }),
  component: Page,
});

function Page() {
  const { id } = Route.useParams();
  const { topic } = Route.useSearch();
  return <CourseNotesPage courseId={id} topicId={topic} />;
}
