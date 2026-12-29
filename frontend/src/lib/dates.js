/** Today in India as YYYY-MM-DD, whatever the clock or time zone of the device.
 * `new Date().toISOString()` is UTC, so between midnight and 5:30 AM it gave yesterday's date. */
export function todayISO(now = new Date()) {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Asia/Kolkata", year: "numeric", month: "2-digit", day: "2-digit" }).format(now);
}

/** Whole days from ISO date a to ISO date b (b later = positive). */
export function daysBetween(a, b) {
  return Math.round((Date.parse(b) - Date.parse(a)) / 86400000);
}
