import { createFileRoute } from "@tanstack/react-router";
import {
  CALENDAR_RESULTS,
  type CalendarResult,
} from "@/features/calendar/results";
import { SettingsPage } from "@/features/settings/settings-page";

export const Route = createFileRoute("/_app/settings")({
  validateSearch: (
    s: Record<string, unknown>,
  ): { calendar?: CalendarResult } => {
    const c = CALENDAR_RESULTS.find((r) => r === s.calendar);
    return c ? { calendar: c } : {};
  },
  component: Page,
});

function Page() {
  const { calendar } = Route.useSearch();
  return <SettingsPage calendar={calendar} />;
}
