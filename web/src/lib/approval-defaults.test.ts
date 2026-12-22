import { describe, expect, it } from 'vitest';
import {
  approvalDefaults,
  asRedistribution,
  asSourceGrade,
  sharedApprovalDefaults,
} from './approval-defaults';

describe('approval defaults', () => {
  it('starts single-document approval from the stored quality and redistribution', () => {
    expect(
      approvalDefaults({ source_quality: 'A', redistribution: 'full_text' }),
    ).toEqual({ sourceQuality: 'A', redistribution: 'full_text' });
  });

  it('falls back to an explicit empty quality and metadata-only redistribution', () => {
    expect(asSourceGrade('Z')).toBe('');
    expect(asSourceGrade('b')).toBe('');
    expect(asRedistribution('unexpected')).toBe('metadata_only');
  });

  it('uses a batch value only when every selected document agrees', () => {
    const gradeA = { source_quality: 'A', redistribution: 'excerpts_only' };
    const gradeB = { source_quality: 'B', redistribution: 'excerpts_only' };
    expect(sharedApprovalDefaults([gradeA, { ...gradeA }])).toEqual({
      sourceQuality: 'A',
      redistribution: 'excerpts_only',
    });
    expect(sharedApprovalDefaults([gradeA, gradeB])).toEqual({
      sourceQuality: '',
      redistribution: 'excerpts_only',
    });
    expect(
      sharedApprovalDefaults([
        gradeA,
        { ...gradeA, redistribution: 'metadata_only' },
      ]),
    ).toEqual({ sourceQuality: 'A', redistribution: 'metadata_only' });
    expect(sharedApprovalDefaults([])).toBeNull();
  });
});
