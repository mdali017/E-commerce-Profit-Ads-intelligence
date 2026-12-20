/** Calendar day as YYYY-MM-DD on the user's own clock. `toISOString()` would give the UTC day,
 *  which is still "yesterday" in Bangladesh until 6 in the morning. */
export function localDateString(date: Date = new Date()): string {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}
