/**
 * Initial values for the document approval controls (PROTOCOL §8.5).
 *
 * A submission can carry a source-quality override and redistribution metadata. The
 * approval form starts from those stored document values so the editor does not have to
 * enter the same choice again; the licence confirmation and the Approve click stay
 * explicit. The helpers also seed a page selection when all selected documents agree.
 */

import type { Redistribution, SourceGrade } from './api';

export const SOURCE_GRADES: readonly SourceGrade[] = ['A', 'B', 'C', 'D'];
export const REDISTRIBUTIONS: readonly Redistribution[] = [
  'metadata_only',
  'excerpts_only',
  'full_text',
];

export interface ApprovalDefaults {
  sourceQuality: SourceGrade | '';
  redistribution: Redistribution;
}

/** The document fields that seed an approval form. */
export interface ApprovalDocument {
  source_quality: string;
  redistribution: string;
}

export function asSourceGrade(value: string): SourceGrade | '' {
  return SOURCE_GRADES.includes(value as SourceGrade) ? (value as SourceGrade) : '';
}

export function asRedistribution(value: string): Redistribution {
  return REDISTRIBUTIONS.includes(value as Redistribution)
    ? (value as Redistribution)
    : 'metadata_only';
}

/** The values the single-document approval form starts with. */
export function approvalDefaults(document: ApprovalDocument): ApprovalDefaults {
  return {
    sourceQuality: asSourceGrade(document.source_quality),
    redistribution: asRedistribution(document.redistribution),
  };
}

/**
 * Seed values for a page selection.
 *
 * A shared value is used only when every selected document has it; a mixed source quality
 * stays empty and must be chosen for the selection. Redistribution falls back to the safe
 * metadata-only value when the selection disagrees.
 */
export function sharedApprovalDefaults(
  documents: readonly ApprovalDocument[],
): ApprovalDefaults | null {
  if (documents.length === 0) return null;
  const grades = new Set(documents.map((document) => asSourceGrade(document.source_quality)));
  const redistributions = new Set(
    documents.map((document) => asRedistribution(document.redistribution)),
  );
  return {
    sourceQuality: grades.size === 1 ? ([...grades][0] ?? '') : '',
    redistribution: redistributions.size === 1 ? ([...redistributions][0] ?? 'metadata_only') : 'metadata_only',
  };
}
