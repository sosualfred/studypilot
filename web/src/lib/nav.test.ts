import { expect, test } from "vitest";
import { navItemFor, pageTitle } from "./nav";

test.each([
  ["/", "Home"],
  ["/capture", "Capture"],
  ["/capture/cap1", "Capture"],
  ["/courses/c1", "Courses"],
  ["/outlines/o1", "Courses"],
  ["/usage", "Usage"],
  ["/settings", "Settings"],
])("%s belongs to %s", (path, label) => {
  expect(navItemFor(path)?.label).toBe(label);
});

test("a path outside every area has no nav item", () => {
  expect(navItemFor("/captures-old")).toBeUndefined();
  expect(navItemFor("/nope")).toBeUndefined();
});

test("page titles name the page, then the app", () => {
  expect(pageTitle("Plan")).toBe("Plan · StudyPilot");
  expect(pageTitle()).toBe("StudyPilot");
});
