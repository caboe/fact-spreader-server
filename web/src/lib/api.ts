import { authenticationFailed } from './auth';
import type { components } from './openapi';

// The native check route parses its body manually (it also accepts multipart), so
// FastAPI inlines this schema in the OpenAPI path rather than registering a component.
export interface CheckInput {
  type: 'text' | 'url' | 'file' | 'image';
  text?: string | null;
  url?: string | null;
  language?: string | null;
}

export interface CheckRequest {
  input: CheckInput;
  persona_id?: string | null;
  response_language?: string | null;
  mode?: 'async' | 'sync';
  fast?: boolean;
  /** also return framing (narrative-layer) statements; they carry no verdict */
  include_narratives?: boolean;
}

export type CheckResponse = components['schemas']['CheckResponse'];
export type FactCheckResult = components['schemas']['FactCheckResult'];
export type JobEnvelope = components['schemas']['JobEnvelope'];
export type Job = components['schemas']['Job'];
export type RawRetrievalRequest = components['schemas']['RawRetrievalRequest'];
export type RawRetrievalResponse = components['schemas']['RawRetrievalResponse'];
export type RetrievalMode = RawRetrievalRequest['mode'];
export type IndexingStatusResponse = components['schemas']['IndexingStatusResponse'];
export type IndexingStatusItem = components['schemas']['IndexingStatusItem'];

export interface SessionInfo {
  user: {
    id: string;
    email: string;
    display_name: string;
    permissions: string[];
    // The account side of direct indexing; the instance side is features.direct_index.
    direct_index_allowed: boolean;
  };
  csrf_token: string;
  totp_setup_required: boolean;
  totp_enabled: boolean;
}

export class ApiError extends Error {
  status: number;
  code: string;
  /** Structured rejection reasons, e.g. capability reasons on a role assignment. */
  reasons: string[];
  constructor(status: number, code: string, detail: string, reasons: string[] = []) {
    super(detail);
    this.status = status;
    this.code = code;
    this.reasons = reasons;
  }
}

let csrfToken = '';
export function setCsrf(token: string): void {
  csrfToken = token;
}

interface ErrorBody {
  code: string;
  detail: string;
  reasons: string[];
}

/**
 * Read the problem response and remember a rejected credential.
 *
 * A missing or expired credential answers `401 authentication_required`, and only that
 * code is a sign-in problem: a wrong password on the sign-in form also answers 401, but
 * with `invalid_credentials`, and a wrong TOTP code with `invalid_totp`. The layout decides
 * later whether the page needs the overlay; this module only reports the failure.
 */
async function readError(response: Response): Promise<ErrorBody> {
  let code = 'http_error';
  let detail = response.statusText;
  let reasons: string[] = [];
  try {
    const payload = (await response.json()) as Record<string, unknown>;
    const error = payload.error as Record<string, unknown> | undefined;
    code = String(error?.code ?? payload.code ?? code);
    detail = String(error?.message ?? payload.detail ?? detail);
    const raw = error?.reasons ?? payload.reasons;
    if (Array.isArray(raw)) reasons = raw.map(String);
  } catch {
    /* HTML error page or empty body */
  }
  if (response.status === 401 && code === 'authentication_required') {
    authenticationFailed.set(true);
  }
  return { code, detail, reasons };
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const body = init.body;
  if (body !== undefined && body !== null && !(body instanceof FormData)) {
    headers.set('Content-Type', 'application/json');
  }
  if (csrfToken && (init.method ?? 'GET') !== 'GET') {
    headers.set('X-CSRF-Token', csrfToken);
  }
  const response = await fetch(path, { ...init, headers, credentials: 'include' });
  if (!response.ok) {
    const { code, detail, reasons } = await readError(response);
    throw new ApiError(response.status, code, detail, reasons);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

export async function getSession(): Promise<SessionInfo | null> {
  const response = await fetch('/api/auth/session', { credentials: 'include' });
  if (response.status === 401) return null;
  if (!response.ok) throw new ApiError(response.status, 'session_failed', 'Session failed.');
  const session = (await response.json()) as SessionInfo;
  setCsrf(session.csrf_token);
  return session;
}

export async function login(
  email: string,
  password: string,
  totp?: string,
): Promise<SessionInfo> {
  const session = await request<SessionInfo>('/api/auth/login', {
    method: 'POST',
    body: JSON.stringify({ email, password, totp_code: totp || undefined }),
  });
  setCsrf(session.csrf_token);
  return session;
}

export async function logout(): Promise<void> {
  await request<void>('/api/auth/logout', { method: 'POST' });
  setCsrf('');
}

export async function createCheck(
  body: CheckRequest,
  file?: File | null,
): Promise<{ status: number; job: Job }> {
  if (file) {
    const form = new FormData();
    form.set('payload', JSON.stringify(body));
    form.set('file', file);
    const response = await fetch('/v1/factcheck', {
      method: 'POST',
      body: form,
      credentials: 'include',
      headers: csrfToken ? { 'X-CSRF-Token': csrfToken } : {},
    });
    if (!response.ok) throw await errorFrom(response);
    const payload = (await response.json()) as { job: Job };
    return { status: response.status, job: payload.job };
  }
  const accepted = await request<{ job: Job }>('/v1/factcheck', {
    method: 'POST',
    body: JSON.stringify(body),
  });
  return { status: 202, job: accepted.job };
}

export async function getJob(jobId: string): Promise<JobEnvelope> {
  return request<JobEnvelope>(`/v1/factcheck/${encodeURIComponent(jobId)}`);
}

export async function getClaim(resultId: string): Promise<{
  result: CheckResponse;
  versions: { result_id: string; version: number; created_at: string; current: boolean }[];
  feedback: { helpful: number; unhelpful: number; incorrect: number; my_feedback: string | null };
}> {
  return request(`/v1/claims/${encodeURIComponent(resultId)}`);
}

export async function listClaims(params: {
  query?: string;
  mine?: boolean;
  verdict?: string;
  from?: string;
  to?: string;
}): Promise<{
  data: {
    result_id: string;
    claim_text: string;
    language: string;
    overall_verdict: string | null;
    topics: string[];
    domain_tags: string[];
    created_at: string;
    preliminary: boolean;
    has_contradiction: boolean;
  }[];
  next_cursor: string | null;
}> {
  const search = new URLSearchParams();
  if (params.query) search.set('query', params.query);
  if (params.mine) search.set('mine', 'true');
  if (params.verdict) search.set('verdict', params.verdict);
  if (params.from) search.set('from', params.from);
  if (params.to) search.set('to', params.to);
  return request(`/v1/claims?${search.toString()}`);
}

export async function sendFeedback(resultId: string, kind: string): Promise<void> {
  await request<void>(`/v1/claims/${encodeURIComponent(resultId)}/feedback`, {
    method: 'POST',
    body: JSON.stringify({ kind }),
  });
}

export async function listPersonas(): Promise<
  { id: string; label: string; output_formats: string[] }[]
> {
  const payload = await request<{
    data: { id: string; factcheck?: { persona_id?: string | null } }[];
  }>('/v1/models');
  // ``factcheck`` is the default alias of the same persona as ``factcheck:analyst``;
  // listing both would show the same persona twice.
  return payload.data
    .filter((model) => model.factcheck?.persona_id && model.id !== 'factcheck')
    .map((model) => ({
      id: model.id,
      label: (model.factcheck?.persona_id ?? model.id)
        .split(/[-_]/)
        .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
        .join(' '),
      output_formats: ['substance', 'persona'],
    }));
}

export async function rawRetrieval(
  body: RawRetrievalRequest,
): Promise<RawRetrievalResponse> {
  return request<RawRetrievalResponse>('/v1/retrieval', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

async function errorFrom(response: Response): Promise<ApiError> {
  const { code, detail, reasons } = await readError(response);
  return new ApiError(response.status, code, detail, reasons);
}

export interface ChatStreamResult {
  jobId: string | null;
}

export async function chatStream(
  model: string,
  messages: { role: string; content: string }[],
  onChunk: (text: string) => void,
): Promise<ChatStreamResult> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json' };
  if (csrfToken) headers['X-CSRF-Token'] = csrfToken;
  const response = await fetch('/v1/chat/completions', {
    method: 'POST',
    credentials: 'include',
    headers,
    body: JSON.stringify({ model, messages, stream: true }),
  });
  if (!response.ok || !response.body) throw await errorFrom(response);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = '';
  let jobId: string | null = null;
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split('\n\n');
    buffer = parts.pop() ?? '';
    for (const part of parts) {
      const line = part
        .split('\n')
        .find((entry) => entry.startsWith('data:'));
      if (!line) continue;
      const payload = line.slice('data:'.length).trim();
      if (!payload || payload === '[DONE]') continue;
      try {
        const chunk = JSON.parse(payload) as {
          choices?: { delta?: { content?: string } }[];
          factcheck?: { job_id?: string };
          error?: { code?: string; message?: string };
        };
        if (chunk.error) {
          await reader.cancel();
          throw new ApiError(
            502,
            chunk.error.code ?? 'stream_error',
            chunk.error.message ?? 'The check stream failed.',
          );
        }
        if (chunk.factcheck?.job_id) jobId = chunk.factcheck.job_id;
        const text = chunk.choices?.[0]?.delta?.content;
        if (text) onChunk(text);
      } catch (cause) {
        if (cause instanceof ApiError) throw cause;
        /* keepalive or partial frame */
      }
    }
  }
  return { jobId };
}

// Changing the second factor re-authenticates the session: the server requires the account
// password and, when a factor is already active, the current TOTP/recovery code. The new
// secret stays pending until `confirmTotp` verifies a code from it (audit finding H3).
export async function startTotpSetup(
  password: string,
  currentCode?: string,
): Promise<{ secret: string; otpauth_uri: string }> {
  return request('/api/auth/totp/setup', {
    method: 'POST',
    body: JSON.stringify({ password, code: currentCode || undefined }),
  });
}

export async function confirmTotp(
  code: string,
  password: string,
  currentCode?: string,
): Promise<{ enabled: boolean; recovery_codes: string[] }> {
  return request('/api/auth/totp/confirm', {
    method: 'POST',
    body: JSON.stringify({ code, password, current_code: currentCode || undefined }),
  });
}

export type ProviderInfo = components['schemas']['ProviderInfo'];
export type ProviderCreate = components['schemas']['ProviderCreate'];
export type ProviderCreated = components['schemas']['ProviderCreated'];
export type ModelInfo = components['schemas']['ModelInfo'];
export type RoleInfo = components['schemas']['RoleInfo'];
export type UserInfo = components['schemas']['UserInfo'];
export type PermissionInfo = components['schemas']['PermissionInfo'];
export type UsageSummary = components['schemas']['UsageSummary'];
export type DataFlowPolicy = components['schemas']['DataFlowPolicy'];
export type RoleBudgets = components['schemas']['RoleBudgets'];
export type RetentionStatus = components['schemas']['RetentionStatus'];
export type RetentionRunResult = components['schemas']['RetentionRunResult'];
export type FourEyesStatus = components['schemas']['FourEyesStatus'];
export type GatePolicy = components['schemas']['GatePolicy'];
export type InterpretationPolicy = components['schemas']['InterpretationPolicy'];
export type InterpretationPolicyState = components['schemas']['InterpretationPolicyState'];
export type DirectIndexPolicy = components['schemas']['DirectIndexPolicy'];
export type BackupStatus = components['schemas']['BackupStatus'];
export type PersonaPreview = components['schemas']['PersonaPreviewResponse'];
export type InstanceBudgetStatus = components['schemas']['InstanceBudgetStatus'];
export type AuditEntry = components['schemas']['AuditEntry'];
export type AuditPage = components['schemas']['AuditPage'];
export type OpsStatus = components['schemas']['OpsStatus'];
export type ReindexAccepted = components['schemas']['ReindexAccepted'];

export async function listProviders(): Promise<ProviderInfo[]> {
  return request('/v1/config/providers');
}

export async function createProvider(body: ProviderCreate): Promise<ProviderCreated> {
  return request('/v1/config/providers', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function deleteProvider(id: string): Promise<void> {
  await request<void>(`/v1/config/providers/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function testProvider(id: string): Promise<{ models: string[]; latency_ms: number }> {
  return request(`/v1/config/providers/${encodeURIComponent(id)}/test`, { method: 'POST' });
}

export async function listModels(): Promise<ModelInfo[]> {
  return request('/v1/config/models');
}

export async function listRoles(): Promise<RoleInfo[]> {
  return request('/v1/config/roles');
}

export async function assignRole(alias: string, modelId: string): Promise<RoleInfo> {
  return request(`/v1/config/roles/${encodeURIComponent(alias)}`, {
    method: 'PUT',
    body: JSON.stringify({ model_id: modelId }),
  });
}

export async function listUsers(): Promise<{ data: UserInfo[] }> {
  return request('/v1/users');
}

/**
 * The permission catalog the user editor derives its role list and tri-state controls from.
 *
 * The server catalog is the only definition; the response also marks a right that stays
 * withheld until the account enables TOTP (PROTOCOL §1.1).
 */
export async function listPermissions(): Promise<{ data: PermissionInfo[] }> {
  return request('/v1/permissions');
}

export interface UserCreateInput {
  email: string;
  display_name: string;
  password: string;
  roles: string[];
  llm_budget_usd?: number;
}

export async function createUser(body: UserCreateInput): Promise<UserInfo> {
  return request('/v1/users', { method: 'POST', body: JSON.stringify(body) });
}

export async function updateUser(id: string, body: Record<string, unknown>): Promise<UserInfo> {
  return request(`/v1/users/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function usageSummary(from?: string, to?: string): Promise<UsageSummary> {
  const search = new URLSearchParams();
  if (from) search.set('from', from);
  if (to) search.set('to', to);
  return request(`/v1/usage/summary?${search.toString()}`);
}

export async function getDataFlow(): Promise<DataFlowPolicy> {
  return request('/v1/config/data-flow');
}

export async function setDataFlow(policy: DataFlowPolicy): Promise<DataFlowPolicy> {
  return request('/v1/config/data-flow', {
    method: 'PUT',
    body: JSON.stringify(policy),
  });
}

export async function getBudgets(): Promise<RoleBudgets> {
  return request('/v1/config/budgets');
}

export async function getOpsStatus(): Promise<OpsStatus> {
  return request('/v1/config/ops');
}

export async function listAudit(params: {
  action?: string;
  actor_id?: string;
  object_type?: string;
  since?: string;
  until?: string;
  limit?: number;
  offset?: number;
}): Promise<AuditPage> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== '') query.set(key, String(value));
  }
  return request(`/v1/config/audit?${query.toString()}`);
}

export async function getInstanceBudget(): Promise<InstanceBudgetStatus> {
  return request('/v1/config/instance-budget');
}

export async function setInstanceBudget(monthlyBudgetUsd: number): Promise<InstanceBudgetStatus> {
  return request('/v1/config/instance-budget', {
    method: 'PUT',
    body: JSON.stringify({ monthly_budget_usd: monthlyBudgetUsd }),
  });
}

export async function setBudgets(roles: Record<string, number>): Promise<RoleBudgets> {
  return request('/v1/config/budgets', {
    method: 'PUT',
    body: JSON.stringify({ roles }),
  });
}

export async function getBackupStatus(): Promise<BackupStatus> {
  return request('/v1/config/backup');
}

export async function getFourEyes(): Promise<FourEyesStatus> {
  return request('/v1/config/four-eyes');
}

export async function setFourEyes(enabled: boolean): Promise<FourEyesStatus> {
  return request('/v1/config/four-eyes', {
    method: 'PUT',
    body: JSON.stringify({ enabled }),
  });
}

/** The instance's minimum source grade for a verdict, and who last set it. */
export async function getGatePolicy(): Promise<GatePolicy> {
  return request('/v1/config/gate');
}

export async function getInterpretationPolicy(): Promise<InterpretationPolicyState> {
  return request('/v1/config/interpretations');
}

export async function setInterpretationPolicy(
  policy: InterpretationPolicy,
  note?: string,
): Promise<InterpretationPolicyState> {
  return request('/v1/config/interpretations', {
    method: 'PUT',
    body: JSON.stringify({ policy, note: note || null }),
  });
}

export async function getDirectIndex(): Promise<DirectIndexPolicy> {
  return request('/v1/config/direct-index');
}

/** A same-value write is a no-op and writes no audit row (PROTOCOL §8.5). */
export async function setDirectIndex(
  enabled: boolean,
  note?: string,
): Promise<DirectIndexPolicy> {
  return request('/v1/config/direct-index', {
    method: 'PUT',
    body: JSON.stringify({ enabled, note: note || undefined }),
  });
}

/** Setting the current value again is a no-op on the server and writes no audit row. */
export async function setGatePolicy(
  minQuality: SourceGrade,
  note?: string,
): Promise<GatePolicy> {
  return request('/v1/config/gate', {
    method: 'PUT',
    body: JSON.stringify({ min_quality: minQuality, note: note || null }),
  });
}

export async function getRetention(): Promise<RetentionStatus> {
  return request('/v1/config/retention');
}

export async function runRetention(dryRun: boolean): Promise<RetentionRunResult> {
  return request('/v1/config/retention/run', {
    method: 'POST',
    body: JSON.stringify({ dry_run: dryRun }),
  });
}

export async function startReindex(): Promise<ReindexAccepted> {
  return request('/v1/config/reindex', {
    method: 'POST',
    body: JSON.stringify({ confirm: true, reason: 'operator UI' }),
  });
}

export async function getReindex(jobId: string): Promise<{
  job_id: string;
  state: string;
  progress: number;
  documents: number;
}> {
  return request(`/v1/config/reindex/${encodeURIComponent(jobId)}`);
}

export async function updateProvider(
  id: string,
  body: { api_key?: string; enabled?: boolean; base_url?: string; is_local?: boolean; name?: string },
): Promise<ProviderInfo> {
  return request(`/v1/config/providers/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function probeModel(
  id: string,
  capabilities: string[] = [],
): Promise<{
  model_id: string;
  results: { capability: string; status: string; detail: string; latency_ms: number }[];
}> {
  return request(`/v1/config/models/${encodeURIComponent(id)}/probe`, {
    method: 'POST',
    body: JSON.stringify({ capabilities }),
  });
}

// --- editorial queue, batch submission and editor lists (Phase 8) ---------------

export type DocumentInfo = components['schemas']['DocumentInfo'];
export type DocumentRole = components['schemas']['DocumentRole'];
export type DocumentSubmitResponse = components['schemas']['DocumentSubmitResponse'];
export type DocumentFigure = components['schemas']['DocumentFigure'];
export type BatchInfo = components['schemas']['BatchInfo'];
export type BatchEstimateResponse = components['schemas']['BatchEstimateResponse'];
export type DeviceInfo = components['schemas']['DeviceInfo'];
export type ApiKeyInfo = components['schemas']['ApiKeyInfo'];
export type ApiKeyCreated = components['schemas']['ApiKeyCreated'];
export type ApiKeyCreate = components['schemas']['ApiKeyCreate'];

export interface ReviewQueue {
  data: DocumentInfo[];
  counts: Record<string, number>;
  /** Documents matching the filters across all pages (PROTOCOL §8.6). */
  total: number;
  returned: number;
  has_more: boolean;
}

export interface ReviewQueueFilters {
  state?: string;
  warning_code?: string;
  q?: string;
  source_quality?: string;
  document_role?: DocumentRole | '';
  publisher?: string;
  language?: string;
  origin?: 'local' | 'imported' | '';
  published_from?: string;
  published_to?: string;
  limit?: number;
}

export type ReviewQueueSort =
  | 'created_at'
  | 'publication_date'
  | 'source_quality'
  | 'title'
  | 'publisher'
  | 'language';
export type SortDirection = 'asc' | 'desc';

export interface ReviewQueueQuery extends ReviewQueueFilters {
  sort?: ReviewQueueSort;
  direction?: SortDirection;
}

/** The filter body of a filtered bulk action; empty values must be omitted. */
export type ReviewQueueFiltersPayload = {
  state?: string;
  warning_code?: string;
  q?: string;
  source_quality?: string;
  document_role?: DocumentRole;
  publisher?: string;
  language?: string;
  origin?: 'local' | 'imported';
  published_from?: string;
  published_to?: string;
};

/** Page mode names explicit ids; filtered mode re-evaluates the queue filter server-side. */
export type BulkQualityRequest =
  | { document_ids: string[]; source_quality: SourceGrade; note?: string }
  | {
      filters: ReviewQueueFiltersPayload;
      source_quality: SourceGrade;
      note?: string;
      dry_run?: boolean;
      expected_count?: number;
    };

export type BulkDeleteRequest =
  | { document_ids: string[] }
  | { filters: ReviewQueueFiltersPayload; dry_run?: boolean; expected_count?: number };

export interface BulkQualityItem {
  document_id: string;
  state?: string;
  source_quality?: string;
  previous_source_quality?: string;
  error?: string;
}

export interface BulkQualityResponse {
  matched: number;
  eligible: number;
  changed: number;
  skipped: number;
  skipped_reasons: Record<string, number>;
  dry_run: boolean;
  results: BulkQualityItem[];
}

export interface BulkDeleteItem {
  document_id: string;
  previous_state?: string;
  error?: string;
}

export interface BulkDeleteResponse {
  matched: number;
  eligible: number;
  deleted: number;
  skipped: number;
  skipped_reasons: Record<string, number>;
  dry_run: boolean;
  results: BulkDeleteItem[];
}

export type Redistribution = components['schemas']['BulkRedistributionSetting']['redistribution'];

/** Reviewed bulk actions (PROTOCOL §8.8); the preview freezes the selection. */
export type BulkActionKind = components['schemas']['BulkActionView']['action']['kind'];
export type BulkActionStatus = components['schemas']['BulkActionView']['status'];
export type BulkActionMode = components['schemas']['BulkActionView']['mode'];
export type BulkActionSetting = components['schemas']['BulkActionView']['action'];
export type BulkActionError = components['schemas']['BulkActionError'];
export type BulkActionSelector = components['schemas']['BulkActionSelector'];
export type BulkActionPreviewRequest = components['schemas']['BulkActionPreviewRequest'];
export type BulkActionView = components['schemas']['BulkActionView'];

export type FederationPeerInfo = components['schemas']['FederationPeerInfo'];
export type FederationPeerList = components['schemas']['FederationPeerList'];
export type FederationPeerCreate = components['schemas']['FederationPeerCreate'];
export type FederationPeerUpdate = components['schemas']['FederationPeerUpdate'];
export type FederationSyncAccepted = components['schemas']['FederationSyncAccepted'];
export type FederationPeerKeyInfo = components['schemas']['FederationPeerKeyInfo'];
export type FederationKeyRotation = components['schemas']['FederationKeyRotation'];

export async function listInstanceKeys(): Promise<FederationPeerKeyInfo[]> {
  return request<FederationPeerKeyInfo[]>('/api/federation/keys');
}

export async function rotateInstanceKey(): Promise<FederationKeyRotation> {
  return request<FederationKeyRotation>('/api/federation/keys/rotate', {
    method: 'POST',
    body: '{}',
  });
}

export async function listFederationPeers(): Promise<FederationPeerList> {
  return request<FederationPeerList>('/api/federation/peers?limit=200');
}

export async function createFederationPeer(
  body: FederationPeerCreate,
): Promise<FederationPeerInfo> {
  return request<FederationPeerInfo>('/api/federation/peers', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function updateFederationPeer(
  id: string,
  body: FederationPeerUpdate,
): Promise<FederationPeerInfo> {
  return request<FederationPeerInfo>(`/api/federation/peers/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function verifyFederationPeer(id: string): Promise<FederationPeerInfo> {
  return request<FederationPeerInfo>(
    `/api/federation/peers/${encodeURIComponent(id)}/verify`,
    { method: 'POST', body: '{}' },
  );
}

export async function syncFederationPeer(id: string): Promise<FederationSyncAccepted> {
  return request<FederationSyncAccepted>(
    `/api/federation/peers/${encodeURIComponent(id)}/sync`,
    { method: 'POST', body: '{}' },
  );
}

export async function deleteFederationPeer(id: string, reason: string): Promise<void> {
  return request<void>(
    `/api/federation/peers/${encodeURIComponent(id)}?reason=${encodeURIComponent(reason)}`,
    { method: 'DELETE' },
  );
}

export async function listReviewQueue(filters: ReviewQueueQuery = {}): Promise<ReviewQueue> {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) {
    if (value !== undefined && value !== null && value !== '') search.set(key, String(value));
  }
  return request(`/v1/review/queue${search.size ? `?${search.toString()}` : ''}`);
}

export async function getIndexingStatus(): Promise<IndexingStatusResponse> {
  return request<IndexingStatusResponse>('/v1/review/indexing');
}

export async function restartDocumentIndex(id: string): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/v1/documents/${encodeURIComponent(id)}/restart-index`, {
    method: 'POST',
  });
}

export async function reparseDocument(id: string): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/v1/documents/${encodeURIComponent(id)}/reparse`, {
    method: 'POST',
  });
}

export async function getDocument(id: string): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}`);
}

export async function getDocumentContent(id: string): Promise<string> {
  const response = await fetch(`/v1/documents/${encodeURIComponent(id)}/content`, {
    credentials: 'include',
  });
  if (!response.ok) {
    // Reading the problem body also reports an expired credential to the login gate.
    await readError(response);
    throw new ApiError(response.status, 'content_failed', 'The document text could not be loaded.');
  }
  return response.text();
}

export type SourceGrade = 'A' | 'B' | 'C' | 'D';

export interface ApprovalInput {
  license_confirmed: boolean;
  redistribution: 'full_text' | 'excerpts_only' | 'metadata_only';
  source_quality: SourceGrade;
  note?: string;
  document_role?: DocumentRole;
}

export async function updateDocumentQuality(
  id: string,
  body: { source_quality: SourceGrade; note?: string },
): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify(body),
  });
}

export async function bulkUpdateDocumentQuality(
  body: BulkQualityRequest,
): Promise<BulkQualityResponse> {
  return request<BulkQualityResponse>('/v1/documents/quality', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** Soft-delete every eligible document of a selection (PROTOCOL §8.8). */
export async function bulkDeleteDocuments(
  body: BulkDeleteRequest,
): Promise<BulkDeleteResponse> {
  return request<BulkDeleteResponse>('/v1/documents/delete', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** Resolve and freeze a selection for review; this changes no document. */
export async function previewBulkAction(
  body: BulkActionPreviewRequest,
): Promise<BulkActionView> {
  return request<BulkActionView>('/v1/documents/bulk/previews', {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

/** Start the frozen preview once; small selections complete and large ones queue. */
export async function startBulkAction(id: string): Promise<BulkActionView> {
  return request<BulkActionView>(
    `/v1/documents/bulk/actions/${encodeURIComponent(id)}/start`,
    { method: 'POST' },
  );
}

export async function getBulkAction(id: string): Promise<BulkActionView> {
  return request<BulkActionView>(`/v1/documents/bulk/actions/${encodeURIComponent(id)}`);
}

/** The caller's queued, running, paused and failed actions (PROTOCOL §8.8). */
export async function listBulkActions(): Promise<BulkActionView[]> {
  const result = await request<components['schemas']['BulkActionList']>(
    '/v1/documents/bulk/actions',
  );
  return result.data ?? [];
}

export async function retryBulkAction(id: string): Promise<BulkActionView> {
  return request<BulkActionView>(
    `/v1/documents/bulk/actions/${encodeURIComponent(id)}/retry`,
    { method: 'POST' },
  );
}

export async function dismissBulkAction(id: string): Promise<BulkActionView> {
  return request<BulkActionView>(
    `/v1/documents/bulk/actions/${encodeURIComponent(id)}/dismiss`,
    { method: 'POST' },
  );
}

export async function approveDocument(id: string, body: ApprovalInput): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}/approve`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function rejectDocument(id: string, reason: string): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}/reject`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function withdrawDocument(id: string, reason: string): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}/withdraw`, {
    method: 'POST',
    body: JSON.stringify({ reason }),
  });
}

export async function reopenDocument(id: string): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}/reopen`, { method: 'POST' });
}

export async function purgeDocument(id: string, reason?: string): Promise<void> {
  return request(`/v1/documents/${encodeURIComponent(id)}/purge`, {
    method: 'POST',
    body: JSON.stringify({ reason: reason || null }),
  });
}

export async function updateDocumentRole(
  id: string,
  documentRole: DocumentRole,
  note?: string,
): Promise<DocumentInfo> {
  return request(`/v1/documents/${encodeURIComponent(id)}/role`, {
    method: 'PATCH',
    body: JSON.stringify({ document_role: documentRole, note: note || null }),
  });
}

/** Delete a submission that has not entered the corpus (a duplicate, for example). */
export async function deleteDocument(id: string): Promise<void> {
  return request(`/v1/documents/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function updateFigure(
  documentId: string,
  figureId: string,
  description: string,
): Promise<DocumentInfo> {
  return request(
    `/v1/documents/${encodeURIComponent(documentId)}/figures/${encodeURIComponent(figureId)}`,
    { method: 'PUT', body: JSON.stringify({ description }) },
  );
}

export interface EditorContradiction {
  id: string;
  statement_text: string;
  result_ids: string[];
  supporting: { result_id?: string; document_id?: string; text?: string }[];
  refuting: { result_id?: string; document_id?: string; text?: string }[];
  state: string;
  detected_at: string;
}

export interface EditorGap {
  id: string;
  normalized_topic: string;
  query: string;
  language: string;
  topics: string[];
  frequency: number;
  sample_result_ids: string[];
  state: string;
  first_seen: string;
  last_seen: string;
}

export async function listContradictions(state?: string): Promise<{
  data: EditorContradiction[];
  counts: { total: number; open: number };
}> {
  const search = new URLSearchParams();
  if (state) search.set('state', state);
  return request(`/v1/editor/contradictions?${search.toString()}`);
}

export async function updateContradiction(id: string, state: string): Promise<void> {
  await request(`/v1/editor/contradictions/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify({ state }),
  });
}

export async function listGaps(params: { state?: string; sort?: string } = {}): Promise<{
  data: EditorGap[];
  counts: { total: number; open: number };
}> {
  const search = new URLSearchParams();
  if (params.state) search.set('state', params.state);
  if (params.sort) search.set('sort', params.sort);
  return request(`/v1/editor/gaps?${search.toString()}`);
}

export async function updateGap(id: string, state: string): Promise<void> {
  await request(`/v1/editor/gaps/${encodeURIComponent(id)}`, {
    method: 'PATCH',
    body: JSON.stringify({ state }),
  });
}

export async function recheckGap(
  id: string,
  limit = 5,
): Promise<{ jobs: Job[]; skipped_budget: number }> {
  return request(`/v1/editor/gaps/${encodeURIComponent(id)}/recheck`, {
    method: 'POST',
    body: JSON.stringify({ limit }),
  });
}

export interface SubmissionMetadata {
  title?: string;
  publisher?: string;
  authors?: string[];
  publication_date?: string;
  url?: string;
  doi?: string;
  dataset_id?: string;
  license?: string;
  redistribution?: string;
  domain_tags?: string[];
  language?: string;
  source_quality_override?: string;
  document_role?: DocumentRole;
}

export interface BatchUploadInput {
  files?: File[];
  archive?: File;
  metadataFile?: File;
  urls?: string[];
  metadata?: SubmissionMetadata;
  acceptEstimate?: boolean;
  force?: boolean;
  /** One confirmation for the whole batch; direct indexing needs it (D155). */
  licenseConfirmed?: boolean;
}

export async function estimateBatch(input: {
  files?: File[];
  archive?: File;
  urls?: string[];
}): Promise<BatchEstimateResponse> {
  const form = new FormData();
  form.set('payload', JSON.stringify({ urls: input.urls ?? [] }));
  for (const file of input.files ?? []) form.append('files', file);
  if (input.archive) form.append('archive', input.archive);
  return request('/v1/documents/batches/estimate', { method: 'POST', body: form });
}

export async function submitBatch(input: BatchUploadInput): Promise<{ batch: BatchInfo }> {
  const form = new FormData();
  form.set(
    'payload',
    JSON.stringify({
      metadata: input.metadata ?? {},
      urls: input.urls ?? [],
      accept_estimate: input.acceptEstimate ?? false,
      force: input.force ?? false,
      license_confirmed: input.licenseConfirmed ?? false,
    }),
  );
  for (const file of input.files ?? []) form.append('files', file);
  if (input.archive) form.append('archive', input.archive);
  if (input.metadataFile) form.append('metadata_file', input.metadataFile);
  return request('/v1/documents/batches', { method: 'POST', body: form });
}

export interface TextDocumentInput {
  text: string;
  metadata?: SubmissionMetadata;
  licenseConfirmed?: boolean;
  force?: boolean;
}

export async function submitTextDocument(input: TextDocumentInput): Promise<DocumentSubmitResponse> {
  return request('/v1/documents', {
    method: 'POST',
    body: JSON.stringify({
      input: { type: 'text', text: input.text },
      metadata: input.metadata ?? {},
      license_confirmed: input.licenseConfirmed ?? false,
      force: input.force ?? false,
    }),
  });
}

export async function getBatch(id: string): Promise<{ batch: BatchInfo }> {
  return request(`/v1/documents/batches/${encodeURIComponent(id)}`);
}

export interface BatchActionResult {
  document_id: string;
  state?: string;
  error?: string;
  message?: string;
}

export async function approveBatch(
  id: string,
  body: {
    document_ids?: string[];
    license_confirmed: boolean;
    redistribution: string;
    source_quality: SourceGrade;
    note?: string;
  },
): Promise<{ results: BatchActionResult[] }> {
  return request(`/v1/documents/batches/${encodeURIComponent(id)}/approve`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function rejectBatch(
  id: string,
  body: { document_ids?: string[]; reason: string },
): Promise<{ results: BatchActionResult[] }> {
  return request(`/v1/documents/batches/${encodeURIComponent(id)}/reject`, {
    method: 'POST',
    body: JSON.stringify(body),
  });
}

export async function retryBatch(
  id: string,
  documentIds: string[] = [],
): Promise<{ results: BatchActionResult[] }> {
  return request(`/v1/documents/batches/${encodeURIComponent(id)}/retry`, {
    method: 'POST',
    body: JSON.stringify({ document_ids: documentIds }),
  });
}

export async function listDevices(): Promise<DeviceInfo[]> {
  return request('/v1/devices');
}

export async function createDevice(
  name: string,
  permissions: string[] = ['claims:submit'],
): Promise<{ device: DeviceInfo; token: string }> {
  return request('/v1/devices', {
    method: 'POST',
    body: JSON.stringify({ name, permissions }),
  });
}

export async function revokeDevice(id: string): Promise<void> {
  await request(`/v1/devices/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export async function listApiKeys(): Promise<ApiKeyInfo[]> {
  return request('/api/api-keys');
}

export async function createApiKey(body: ApiKeyCreate): Promise<ApiKeyCreated> {
  return request('/api/api-keys', { method: 'POST', body: JSON.stringify(body) });
}

export async function revokeApiKey(id: string): Promise<void> {
  await request(`/api/api-keys/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

// --- curation settings: publishers, personas, methodology (Phase 8) ------------

export type PersonaConfig = components['schemas']['PersonaInfo'];
export type PublisherListInfo = components['schemas']['PublisherListInfo'];
export type MethodologySummary = components['schemas']['MethodologySummary'];

export interface PublisherOverrideInput {
  key: string;
  grade?: string;
  disputed?: boolean;
  note?: string;
}

export async function listPublishers(): Promise<PublisherListInfo> {
  return request('/v1/config/publishers');
}

export async function savePublisherOverrides(
  entries: PublisherOverrideInput[],
): Promise<PublisherListInfo> {
  return request('/v1/config/publishers/overrides', {
    method: 'PUT',
    body: JSON.stringify({ entries }),
  });
}

export async function publisherDiff(): Promise<
  { key: string; publisher: string | null; field: string; shipped: unknown; local: unknown }[]
> {
  return request('/v1/config/publishers/diff');
}

export async function listPersonaConfig(): Promise<PersonaConfig[]> {
  return request('/v1/config/personas');
}

export async function savePersona(
  id: string,
  body: Record<string, unknown>,
): Promise<PersonaConfig> {
  return request(`/v1/config/personas/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function previewPersona(id: string, language: string): Promise<PersonaPreview> {
  return request(`/v1/config/personas/${encodeURIComponent(id)}/preview`, {
    method: 'POST',
    body: JSON.stringify({ language }),
  });
}

export async function deletePersona(id: string): Promise<void> {
  await request(`/v1/config/personas/${encodeURIComponent(id)}`, { method: 'DELETE' });
}

export interface ChecklistInfo {
  topic: string;
  name: string;
  version: number;
  staleness_days: number;
  confounders: { id: string; label: string; retrieval_hint: string }[];
}

export interface PatternInfo {
  id: string;
  name?: string;
  definition?: string;
  mechanism?: string;
  [key: string]: unknown;
}

export interface MethodologyInfo {
  patterns_version: string;
  version: number;
  checklists: ChecklistInfo[];
  patterns: PatternInfo[];
  overrides: Record<string, unknown>;
}

export async function getMethodology(): Promise<MethodologyInfo> {
  return request('/v1/config/methodology');
}

export async function saveChecklist(
  topic: string,
  body: { staleness_days?: number; confounders?: { id: string; label?: string; retrieval_hint?: string }[] },
): Promise<MethodologyInfo> {
  return request(`/v1/config/methodology/checklists/${encodeURIComponent(topic)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function savePattern(
  id: string,
  body: { name?: string; definition?: string; mechanism?: string },
): Promise<MethodologyInfo> {
  return request(`/v1/config/methodology/patterns/${encodeURIComponent(id)}`, {
    method: 'PUT',
    body: JSON.stringify(body),
  });
}

export async function moderationTest(): Promise<{
  backend: string;
  flagged: boolean;
  categories: string[];
}> {
  return request('/v1/config/moderation-test', {
    method: 'POST',
    body: JSON.stringify({ confirm: true }),
  });
}

export type InstanceInfo = components['schemas']['InstanceInfo'];

export async function getInstance(): Promise<InstanceInfo> {
  return request('/v1/instance');
}

// --- first-run setup wizard (Phase 5 backend, Phase 8 UI) ----------------------

export type SetupStatus = components['schemas']['SetupStatus'];
export type SetupAdminCreated = components['schemas']['SetupAdminCreated'];

export async function setupStatus(): Promise<SetupStatus> {
  return request('/api/setup/status');
}

export async function setupAdmin(body: {
  token: string;
  email: string;
  password: string;
  display_name: string;
}): Promise<SetupAdminCreated> {
  return request('/api/setup/admin', { method: 'POST', body: JSON.stringify(body) });
}

export async function setupConfirmTotp(
  token: string,
  code: string,
): Promise<{ recovery_codes: string[] }> {
  return request('/api/setup/admin/totp', {
    method: 'POST',
    body: JSON.stringify({ token, code }),
  });
}

export async function setupOrganization(body: {
  name: string;
  organization?: string;
  contact?: string;
  overview_public: boolean;
  monthly_budget_usd?: number;
  /** Wizard choice: B (the default) or D; A and C are chosen in the console. */
  gate_min_quality?: SourceGrade;
  /** Omitted keeps the mode off; per-account enablement happens under Admin → Users. */
  direct_index_enabled?: boolean;
}): Promise<SetupStatus> {
  return request('/api/setup/organization', { method: 'POST', body: JSON.stringify(body) });
}

export async function setupProvider(body: {
  name: string;
  base_url: string;
  api_key?: string;
  is_local: boolean;
  use: 'chat' | 'embedding';
}): Promise<{ provider_id: string; models: string[]; tested_at: string }> {
  return request('/api/setup/provider', { method: 'POST', body: JSON.stringify(body) });
}

export type SetupEmbeddingTest = components['schemas']['SetupEmbeddingTest'];

export async function setupEmbeddingTest(body: {
  model: string;
  multilingual: boolean;
}): Promise<SetupEmbeddingTest> {
  return request('/api/setup/embedding-test', { method: 'POST', body: JSON.stringify(body) });
}

export async function setupModels(body: {
  chat_model: string;
  embedding_model: string;
  embedding_dim?: number;
  multilingual: boolean;
}): Promise<{ aliases: string[]; chat_model: string; embedding_model: string }> {
  return request('/api/setup/models', { method: 'POST', body: JSON.stringify(body) });
}

export async function setupModerationTest(): Promise<{
  backend: string;
  flagged: boolean;
  categories: string[];
}> {
  return request('/api/setup/moderation-test', { method: 'POST', body: '{}' });
}

export async function setupComplete(): Promise<{ complete: boolean; instance_id: string }> {
  return request('/api/setup/complete', { method: 'POST', body: '{}' });
}
