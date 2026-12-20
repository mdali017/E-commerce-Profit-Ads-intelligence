/** A delivery or return rate for a card: "—" while no parcel has finished yet, since 0% would look like a failure. */
export function outcomeRate(percent: number, delivered: number, returned: number): string {
  return delivered + returned > 0 ? `${percent}%` : "—";
}
