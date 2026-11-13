import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { BookOpenIcon } from "lucide-react";
import { afterEach, expect, test, vi } from "vitest";
import { EmptyState } from "./empty-state";
import { FormField } from "./form-field";
import { InlineError } from "./inline-error";
import { LoadingSkeleton } from "./loading-skeleton";
import { PageHeader } from "./page-header";

afterEach(cleanup);

test("the page header is the h1 with its description and actions", () => {
  render(
    <PageHeader
      title="Plan"
      description="By week."
      actions={<button>Print</button>}
    />,
  );
  expect(screen.getByRole("heading", { level: 1, name: "Plan" })).toBeTruthy();
  expect(screen.getByText("By week.")).toBeTruthy();
  expect(screen.getByRole("button", { name: "Print" })).toBeTruthy();
});

test("an inline error shows the server's message and retries once at a time", async () => {
  let done!: () => void;
  const onRetry = vi.fn(() => new Promise<void>((r) => (done = r)));
  render(
    <InlineError
      title="Could not load courses."
      error={{
        status: 503,
        title: "Upstream unavailable",
        detail: "Try later.",
      }}
      onRetry={onRetry}
    />,
  );
  const alert = screen.getByRole("alert");
  expect(alert.textContent).toContain("Could not load courses.");
  expect(alert.textContent).toContain("Try later.");
  fireEvent.click(screen.getByRole("button", { name: "Retry" }));
  fireEvent.click(await screen.findByRole("button", { name: "Retrying..." }));
  expect(onRetry).toHaveBeenCalledTimes(1);
  done();
  expect(await screen.findByRole("button", { name: "Retry" })).toBeTruthy();
});

test("an inline error without a server message says to try again", () => {
  render(
    <InlineError
      title="Could not load usage."
      error={new TypeError("Failed to fetch")}
    />,
  );
  expect(screen.getByRole("alert").textContent).toBe(
    "Could not load usage.Try again in a moment.",
  );
  expect(screen.queryByRole("button")).toBeNull();
});

test("an empty state names what is missing and the next step", () => {
  render(
    <EmptyState
      icon={BookOpenIcon}
      title="No courses yet"
      description="Add one to track its grades."
      action={<a href="/courses">Add a course</a>}
    />,
  );
  expect(screen.getByText("No courses yet")).toBeTruthy();
  expect(screen.getByText("Add one to track its grades.")).toBeTruthy();
  expect(screen.getByRole("link", { name: "Add a course" })).toBeTruthy();
});

test("a loading skeleton is announced by its label only", () => {
  render(<LoadingSkeleton rows={2} label="Loading deadlines" />);
  expect(screen.getByRole("status").textContent).toBe("Loading deadlines");
});

test("a form field ties its hint and error to the control", () => {
  render(
    <FormField id="amount" label="Amount" hint="In dollars." error="Too big.">
      {(control) => <input {...control} />}
    </FormField>,
  );
  const input = screen.getByRole("textbox", {
    name: "Amount",
    description: "In dollars. Too big.",
  });
  expect(input.getAttribute("aria-invalid")).toBe("true");
});
