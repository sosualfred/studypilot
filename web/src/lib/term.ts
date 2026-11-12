const SEASONS = ["winter", "summer", "fall"];

/** Sort key for a "2027-winter" term: later terms are larger. */
export function termOrder(term: string): number {
  const [year, season] = term.split("-");
  return Number(year) * 10 + SEASONS.indexOf(season);
}

/** "2027-winter" as "Winter 2027". Anything else is returned as is. */
export function termLabel(term: string): string {
  const [year, season] = term.split("-");
  if (!year || !season) return term;
  return `${season[0].toUpperCase()}${season.slice(1)} ${year}`;
}
