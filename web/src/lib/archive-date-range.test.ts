import { describe, expect, it } from 'vitest';
import { archiveDateRangeIsValid } from './archive-date-range';

describe('archive date range', () => {
  it('accepts optional and equal bounds from native date inputs', () => {
    expect(archiveDateRangeIsValid('', '')).toBe(true);
    expect(archiveDateRangeIsValid('2026-02-03', '')).toBe(true);
    expect(archiveDateRangeIsValid('', '2026-02-03')).toBe(true);
    expect(archiveDateRangeIsValid('2026-02-03', '2026-02-03')).toBe(true);
  });

  it('rejects an end date before the start date', () => {
    expect(archiveDateRangeIsValid('2026-02-04', '2026-02-03')).toBe(false);
  });
});
