// Display rules. Every figure the page shows passes through one of these, so a
// value reads the same in the table, the bars and the sentences.

export const usd = (x: number) => `$${x < 10 ? x.toFixed(2) : x.toFixed(1)}`;
/** Four decimals, for a spread between two records that rounds to one cent. */
export const usd4 = (x: number) => `$${x.toFixed(4)}`;
export const ms = (x: number) => (x >= 1000 ? `${(x / 1000).toFixed(2)} s` : `${x < 100 ? x.toFixed(1) : x.toFixed(0)} ms`);
export const msShort = (x: number) => (x < 100 ? x.toFixed(1) : x.toFixed(0));
export const times = (x: number) => `${x.toFixed(2)}×`;
export const tps = (x: number) => (x >= 100 ? x.toFixed(0) : x.toFixed(1));
export const int = (x: number) => x.toLocaleString("en-US");
export const perHour = (x: number) => `$${x.toFixed(2)}/hr`;

/** "1.6 times" when the ratio is near a round number, else two decimals. */
export const ratio = (x: number) => `${x >= 10 ? x.toFixed(0) : x.toFixed(1)} times`;

export const identityText = (id?: string) =>
  id === "captured" ? "identity read from the device" : "identity reported by the operator";
export const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** Joins with commas and "and". */
export function list(items: string[]): string {
  if (items.length <= 1) return items.join("");
  if (items.length === 2) return `${items[0]} and ${items[1]}`;
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
