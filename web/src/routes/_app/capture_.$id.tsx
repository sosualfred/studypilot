import { createFileRoute } from "@tanstack/react-router";
import { CaptureDetailPage } from "@/features/capture/capture-detail";

export const Route = createFileRoute("/_app/capture_/$id")({
  component: Page,
});

function Page() {
  const { id } = Route.useParams();
  return <CaptureDetailPage id={id} />;
}
