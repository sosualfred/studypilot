import { expect, test } from "vitest";
import { daysFromToday, fromNow, toLocal, toUtc, weekStart } from "./time";

const TZ = "America/Toronto";

// Golden cases from ALGORITHMS.md section 1.
test.each([
  ["2027-03-08", "19:00", "2027-03-09T00:00:00Z"], // EST, before the March 14 change
  ["2027-04-20", "09:00", "2027-04-20T13:00:00Z"], // EDT
  ["2026-11-02", "10:00", "2026-11-02T15:00:00Z"], // EST, after the November 1 change
  ["2027-03-14", "02:30", "2027-03-14T07:30:00Z"], // gap, shifted to 03:30 EDT
  ["2027-02-14", "23:59", "2027-02-15T04:59:00Z"], // an all-day due date
  ["2026-11-01", "01:30", "2026-11-01T05:30:00Z"], // ambiguous, earlier instant (EDT)
])("toUtc(%s %s) is %s", (date, time, utc) => {
  expect(toUtc(date, time, TZ)).toBe(utc);
});

test("ambiguous times east of UTC also take the earlier instant", () => {
  expect(toUtc("2027-10-31", "02:30", "Europe/Paris")).toBe(
    "2027-10-31T00:30:00Z",
  );
});

test("toLocal reverses toUtc across both DST changes", () => {
  expect(toLocal("2027-03-09T00:00:00Z", TZ)).toEqual({
    date: "2027-03-08",
    time: "19:00",
  });
  expect(toLocal("2027-03-14T07:30:00Z", TZ)).toEqual({
    date: "2027-03-14",
    time: "03:30",
  });
  expect(toLocal("2026-11-01T04:00:00Z", TZ).time).toBe("00:00");
});

test("weekStart and daysFromToday use local calendar days", () => {
  expect(weekStart("2027-02-14")).toBe("2027-02-08"); // Sunday
  expect(weekStart("2027-02-15")).toBe("2027-02-15"); // Monday
  const now = Date.parse("2027-02-14T23:00:00Z"); // 18:00 Toronto
  expect(daysFromToday("2027-02-15T04:59:00Z", TZ, now)).toBe(0);
  expect(daysFromToday("2027-02-15T05:00:00Z", TZ, now)).toBe(1);
});

test.each([
  [8 * 60_000, "in 8 minutes"],
  [90 * 60_000, "in 2 hours"],
  [66 * 86_400_000, "in 66 days"],
  [-5 * 60_000, "in 1 minute"], // past or now reads as the next minute
])("fromNow(+%i ms) is %s", (ms, text) => {
  const now = Date.parse("2026-11-13T20:00:00Z");
  expect(fromNow(new Date(now + ms).toISOString(), now)).toBe(text);
});
