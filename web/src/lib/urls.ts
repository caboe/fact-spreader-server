/**
 * Return a URL that is safe to place in an `href`, or null.
 *
 * Document and evidence URLs come from uploads, fetched pages and peers, so a value may
 * be `javascript:`, `file:`, `data:` or protocol-relative. Only an absolute http(s) URL is
 * a source link (audit finding M13).
 */
export function safeHttpUrl(value: string | null | undefined): string | null {
  if (!value) return null;
  const text = value.trim();
  if (!text) return null;
  if (/[\u0000-\u001f\u007f]/.test(text)) return null;
  return /^https?:\/\//i.test(text) ? text : null;
}
