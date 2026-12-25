/** Date-only bounds from the archive's native date inputs. */
export function archiveDateRangeIsValid(from: string, to: string): boolean {
  // Native date inputs emit YYYY-MM-DD, whose lexical order is chronological.
  return !from || !to || from <= to;
}
