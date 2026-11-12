/** "2026-fall" as "Fall 2026". Anything else stays as it is. */
export function termLabel(term: string) {
  const m = /^(\d{4})-(winter|summer|fall)$/.exec(term);
  return m ? `${m[2][0].toUpperCase()}${m[2].slice(1)} ${m[1]}` : term;
}

/** "1 topic", "2 topics". */
export function plural(n: number, word: string) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}
