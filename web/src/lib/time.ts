export const DAY = 86_400_000;

function parts(ms: number, timeZone: string) {
  const out: Record<string, string> = {};
  const fmt = new Intl.DateTimeFormat("en-US", {
    timeZone,
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  });
  for (const p of fmt.formatToParts(ms)) out[p.type] = p.value;
  return out;
}

/** The wall clock in `timeZone` at instant `ms`, read as if it were UTC. */
function wall(ms: number, timeZone: string) {
  const p = parts(ms, timeZone);
  return Date.UTC(+p.year, +p.month - 1, +p.day, +p.hour, +p.minute);
}

/** An instant as local "YYYY-MM-DD" and "HH:MM" in `timeZone`. */
export function toLocal(at: string | number, timeZone: string) {
  const p = parts(typeof at === "string" ? Date.parse(at) : at, timeZone);
  return {
    date: `${p.year}-${p.month}-${p.day}`,
    time: `${p.hour}:${p.minute}`,
  };
}

/**
 * A local wall time in `timeZone` as a UTC ISO string, with the backend's zoneinfo rules
 * (ALGORITHMS.md section 1): an ambiguous time takes the earlier instant (fold=0), and a
 * time in the spring-forward gap moves forward by the gap.
 */
export function toUtc(date: string, time: string, timeZone: string): string {
  const [y, mo, d] = date.split("-").map(Number);
  const [h, mi] = time.split(":").map(Number);
  const target = Date.UTC(y, mo - 1, d, h, mi);
  // Try the offsets a day before and a day after; DST changes are months apart.
  const tries = [target - DAY, target + DAY].map(
    (t) => target - (wall(t, timeZone) - t),
  );
  const fits = tries.filter((t) => wall(t, timeZone) === target);
  const ms = fits.length ? Math.min(...fits) : tries[0];
  return new Date(ms).toISOString().replace(".000Z", "Z");
}

/** Monday of the week that holds the local date `date` ("YYYY-MM-DD"). */
export function weekStart(date: string) {
  const ms = Date.parse(date);
  const fromMonday = (new Date(ms).getUTCDay() + 6) % 7;
  return new Date(ms - fromMonday * DAY).toISOString().slice(0, 10);
}

/** Calendar days from today to `iso`, both in `timeZone`. */
export function daysFromToday(iso: string, timeZone: string, now: number) {
  const day = (at: string | number) => Date.parse(toLocal(at, timeZone).date);
  return Math.round((day(iso) - day(now)) / DAY);
}

const UNITS: [Intl.RelativeTimeFormatUnit, number][] = [
  ["day", DAY],
  ["hour", 3_600_000],
  ["minute", 60_000],
];

/** "in 8 minutes", "in 3 days": the time until `iso` in its largest whole unit, at least a minute. */
export function fromNow(iso: string, now: number) {
  const ms = Math.max(Date.parse(iso) - now, 60_000);
  const [unit, size] = UNITS.find(([, size]) => ms >= size) ?? UNITS[2];
  return new Intl.RelativeTimeFormat("en").format(Math.round(ms / size), unit);
}

export function formatInZone(iso: string, timeZone: string, dateOnly = false) {
  try {
    return new Intl.DateTimeFormat("en-CA", {
      dateStyle: "medium",
      ...(dateOnly ? {} : { timeStyle: "short" }),
      timeZone,
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

/** The term holding local date `date`: winter January to April, summer May to August, fall after. */
export function termOf(date: string) {
  const [year, month] = date.split("-").map(Number);
  const season = month <= 4 ? "winter" : month <= 8 ? "summer" : "fall";
  return `${year}-${season}`;
}
