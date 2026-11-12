import { createFileRoute } from "@tanstack/react-router";
import { PlanPage } from "@/features/plan/plan-page";

export const Route = createFileRoute("/_app/plan")({ component: PlanPage });
