/** "2026-fall" as "Fall 2026". Anything else stays as it is. */
export function termLabel(term: string) {
  const m = /^(\d{4})-(winter|summer|fall)$/.exec(term);
  return m ? `${m[2][0].toUpperCase()}${m[2].slice(1)} ${m[1]}` : term;
}

const SEASONS = ["winter", "summer", "fall"];

/** Sorts "2026-fall", "2026-summer", "2026-winter", "2025-fall". As text, winter comes first. */
export function newestTermFirst(a: string, b: string) {
  const rank = (term: string) => {
    const [year, season] = term.split("-");
    return Number(year) * 3 + SEASONS.indexOf(season);
  };
  return rank(b) - rank(a);
}

/** "1 topic", "2 topics". */
export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** "a", "a and b", "a, b and c". */
export function andList(items: string[]) {
  return items.length < 2
    ? items.join("")
    : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
