import axios from 'axios';
import { attachAuthRedirect } from '../lib/authRedirect';

// Default to relative paths so requests go through the Vite proxy. This
// makes the app portable — works on localhost, on benjbara.ddns.net, or
// behind any tunnel without rebuilds. Override with VITE_API_URL only if
// you specifically need a different backend host.
const BACKEND_URL = import.meta.env.VITE_API_URL || '';
const API_KEY = import.meta.env.VITE_STUDIO_API_KEY || '';

const api = axios.create({
  baseURL: `${BACKEND_URL}/api/v1`,
  withCredentials: true, // send the JWT cookie on every call
  headers: {
    'Content-Type': 'application/json',
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
  },
});
attachAuthRedirect(api);

// Types
export interface Entrepreneur {
  id: string;
  name: string;
  company?: string;
  email?: string;
  industry?: string;
  description?: string;
  created_at?: string;
  bp_count?: number;
  business_plans?: BusinessPlan[];
}

export interface BusinessPlan {
  id: string;
  title: string;
  status: string;
  created_at?: string;
  entrepreneur_id?: string;
  entrepreneur_name?: string;
  company?: string;
  tabs?: Tab[];
}

export interface Tab {
  id: string;
  name: string;
  slug: string;
  order_index: number;
  icon?: string;
  cards: Card[];
}

export interface Card {
  id: string;
  title: string;
  content_md: string;
  order_index: number;
  layout?: 'full' | 'half' | 'third';
  /** Set to 'unreviewed' while an agent change awaits accept/undo. */
  review_state?: 'unreviewed' | null;
  review_kind?: 'create' | 'update' | null;
}

/** A card the agent changed that hasn't been accepted or undone yet. */
export interface PendingChange {
  card_id: string;
  title: string;
  content_md: string;
  kind: 'create' | 'update';
  agent_name: string | null;
  changed_at: string | null;
  tab_slug: string;
  tab_name: string;
  /** Pre-change content; null when the agent created the card. */
  baseline_content: string | null;
  baseline_title: string | null;
}

export interface Conversation {
  id: string;
  title: string;
  message_count: number;
  created_at: string;
  updated_at: string;
  last_message_preview?: string;
  /** BP ownership — used to detect stale cross-BP conversation pointers
   * in WorkspacePage's auto-restore effect. The backend already scopes
   * each conversation to a BP; we just need it surfaced on the wire. */
  business_plan_id?: string;
}

export interface Message {
  id: string;
  role: string;
  content: string;
  tool_name?: string;
  tool_call_id?: string;
  order_index: number;
  created_at: string;
}

// API Functions
export async function getEntrepreneurs(): Promise<Entrepreneur[]> {
  const response = await api.get('/entrepreneurs/');
  return response.data.entrepreneurs;
}

export async function getEntrepreneur(id: string): Promise<Entrepreneur> {
  const response = await api.get(`/entrepreneurs/${id}`);
  return response.data;
}

export async function createEntrepreneur(data: {
  name: string;
  company?: string;
  email?: string;
  industry?: string;
}): Promise<Entrepreneur> {
  const response = await api.post('/entrepreneurs/', data);
  return response.data;
}

export async function createBusinessPlan(
  entrepreneurId: string,
  title: string
): Promise<BusinessPlan> {
  const response = await api.post(`/entrepreneurs/${entrepreneurId}/business-plans`, {
    title,
  });
  return response.data;
}

export async function updateBusinessPlan(
  entrepreneurId: string,
  bpId: string,
  data: { title?: string; teaser_md?: string }
): Promise<void> {
  await api.patch(`/entrepreneurs/${entrepreneurId}/business-plans/${bpId}`, data);
}

export async function updateEntrepreneur(
  entrepreneurId: string,
  data: {
    name?: string;
    company?: string;
    email?: string;
    industry?: string;
    description?: string;
    discoverable?: boolean;
  },
): Promise<void> {
  await api.patch(`/entrepreneurs/${entrepreneurId}`, data);
}

export async function deleteBusinessPlan(
  entrepreneurId: string,
  bpId: string
): Promise<void> {
  await api.delete(`/entrepreneurs/${entrepreneurId}/business-plans/${bpId}`);
}

export async function duplicateBusinessPlan(
  entrepreneurId: string,
  bpId: string
): Promise<BusinessPlan> {
  const response = await api.post(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/duplicate`
  );
  return response.data;
}

export async function deleteEntrepreneur(entrepreneurId: string): Promise<void> {
  await api.delete(`/entrepreneurs/${entrepreneurId}`);
}

// ---------------------------------------------------------------------------
// Investor Pack export (Excel + Word + PDF)
// ---------------------------------------------------------------------------

export interface ExportJobFile {
  name: string;
  path: string;
  file_type?: string;
  file_size?: number;
}

export interface ExportJob {
  job_id: string;
  bp_id: string;
  entrepreneur_id?: string | null;
  status: string;
  step: string;
  progress: number;
  folder_path?: string | null;
  files: ExportJobFile[];
  error?: string | null;
  started_at?: string;
  finished_at?: string | null;
}

export async function generateInvestorPack(
  bpId: string,
  entrepreneurId?: string
): Promise<{ job_id: string; bp_id: string; status: string }> {
  const params = entrepreneurId ? { entrepreneur_id: entrepreneurId } : {};
  const response = await api.post(
    `/export/business-plan/${bpId}/investor-pack`,
    null,
    { params }
  );
  return response.data;
}

export async function getExportJob(jobId: string): Promise<ExportJob> {
  const response = await api.get(`/export/jobs/${jobId}`);
  return response.data;
}

export interface LastExportInfo {
  last_export_at: string | null;
  last_export_folder: string | null;
  updated_at: string | null;
}

export async function getLastExport(bpId: string): Promise<LastExportInfo> {
  const response = await api.get(`/export/business-plan/${bpId}/last-export`);
  return response.data;
}

export async function getBusinessPlanStructure(
  entrepreneurId: string,
  bpId: string
): Promise<BusinessPlan> {
  const response = await api.get(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}`
  );
  return response.data;
}

// ── BP readiness ──────────────────────────────────────────────────────────
export type ReadinessStatus = 'missing' | 'thin' | 'solid';
export type ReadinessVerdict =
  | 'investor_ready'
  | 'getting_there'
  | 'early'
  | 'needs_fixes'
  | 'unknown';

export interface ReadinessSection {
  slug: string;
  name: string;
  order: number;
  status: ReadinessStatus;
  score: number;
  word_count: number;
  feedback: string[];
}

export interface ReadinessGap {
  slug: string;
  section: string;
  severity: 'high' | 'medium';
  prompt: string;
  signals: string[];
}

export interface BPReadiness {
  bp_id: string;
  overall: number;
  verdict: ReadinessVerdict;
  sections: ReadinessSection[];
  whats_missing: ReadinessGap[];
  financial_issues: string[];
}

export async function getBusinessPlanReadiness(
  entrepreneurId: string,
  bpId: string
): Promise<BPReadiness> {
  const response = await api.get(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/readiness`
  );
  return response.data;
}

// ─── Agent-change review ───────────────────────────────────────────

export async function getPendingChanges(
  entrepreneurId: string,
  bpId: string
): Promise<PendingChange[]> {
  const r = await api.get(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/pending-changes`
  );
  return r.data.changes ?? [];
}

export async function acceptCardChange(cardId: string): Promise<void> {
  await api.post(`/entrepreneurs/cards/${cardId}/review/accept`);
}

export async function undoCardChange(
  cardId: string
): Promise<{ action: 'restored' | 'deleted' | 'noop' }> {
  const r = await api.post(`/entrepreneurs/cards/${cardId}/review/undo`);
  return r.data;
}

export async function acceptAllChanges(
  entrepreneurId: string,
  bpId: string
): Promise<number> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/review/accept-all`
  );
  return r.data.count ?? 0;
}

export async function undoAllChanges(
  entrepreneurId: string,
  bpId: string
): Promise<number> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/review/undo-all`
  );
  return r.data.count ?? 0;
}

export async function addCard(
  entrepreneurId: string,
  bpId: string,
  tabSlug: string,
  title: string,
  content: string
): Promise<{ card_id: string }> {
  const response = await api.post(
    `/entrepreneurs/${entrepreneurId}/business-plans/${bpId}/tabs/${tabSlug}/cards`,
    { title, content }
  );
  return response.data;
}

export async function updateCard(
  cardId: string,
  data: { title?: string; content?: string }
): Promise<void> {
  await api.patch(`/entrepreneurs/cards/${cardId}`, data);
}

export async function deleteCard(cardId: string): Promise<void> {
  await api.delete(`/entrepreneurs/cards/${cardId}`);
}

export interface CardVersion {
  id: string;
  title: string;
  content_md: string;
  snapshotted_at: string;
  agent_name: string;
}

export async function listCardVersions(cardId: string): Promise<CardVersion[]> {
  const response = await api.get(`/entrepreneurs/cards/${cardId}/versions`);
  return response.data.versions;
}

// ─── Tags ──────────────────────────────────────────────────────────

export interface BPTag {
  namespace: string;
  value: string;
}

export async function getBPTags(bpId: string): Promise<BPTag[]> {
  const r = await api.get(`/business-plans/${bpId}/tags`);
  return r.data.tags ?? [];
}

// ─── Admin (read-everything) ──────────────────────────────────────

export async function adminStats(): Promise<Record<string, number>> {
  const r = await api.get('/admin/stats');
  return r.data;
}

export const ADMIN_PAGE_SIZE = 50;

export interface AdminPageParams {
  limit?: number;
  offset?: number;
}

export async function adminListUsers(params: AdminPageParams = {}): Promise<unknown[]> {
  const r = await api.get('/admin/users', { params });
  return r.data.users;
}

export async function adminListEntrepreneurs(params: AdminPageParams = {}): Promise<unknown[]> {
  const r = await api.get('/admin/entrepreneurs', { params });
  return r.data.entrepreneurs;
}

export async function adminListInvestors(params: AdminPageParams = {}): Promise<unknown[]> {
  const r = await api.get('/admin/investors', { params });
  return r.data.investors;
}

export async function adminListBPs(params: AdminPageParams = {}): Promise<unknown[]> {
  const r = await api.get('/admin/bps', { params });
  return r.data.bps;
}

export async function adminListArtefacts(params: AdminPageParams = {}): Promise<unknown[]> {
  const r = await api.get('/admin/artefacts', { params });
  return r.data.artefacts;
}

// ─── Admin · Tag governance ───────────────────────────────────────

export interface PendingTag {
  id: string;
  namespace: string;
  value: string;
  definition: string | null;
  proposed_source: string | null;
  created_at: string | null;
  usage_count: number;
}

export interface MasterTag {
  id: string;
  value: string;
  definition: string | null;
  parent_id: string | null;
  parent_value: string | null;
  usage: number;
}

export interface TagDecision {
  id: string;
  action: string;
  reasoning: string | null;
  decided_by: string;
  ts: string | null;
  tag_id: string;
  namespace: string;
  value: string;
  target_id: string | null;
  target_value: string | null;
}

export interface TagAgentRunResult {
  status: string;
  decisions: Array<{ action: string; reasoning: string }>;
  reviewed?: number;
}

export async function adminListPendingTags(limit = 50): Promise<PendingTag[]> {
  const r = await api.get('/admin/tags/pending', { params: { limit } });
  return r.data.tags ?? [];
}

export async function adminListMasterVocab(): Promise<Record<string, MasterTag[]>> {
  const r = await api.get('/admin/tags/master');
  return r.data ?? {};
}

export async function adminListTagDecisions(limit = 50): Promise<TagDecision[]> {
  const r = await api.get('/admin/tags/decisions', { params: { limit } });
  return r.data.decisions ?? [];
}

export async function adminRunTagAgent(maxTags = 10): Promise<TagAgentRunResult> {
  const r = await api.post('/admin/tag-agent/run', { max_tags: maxTags });
  return r.data;
}

export async function restoreCardVersion(
  cardId: string,
  versionId: string
): Promise<void> {
  await api.post(`/entrepreneurs/cards/${cardId}/versions/${versionId}/restore`);
}

// Conversation API Functions
export async function getConversations(entrepreneurId: string, businessPlanId?: string): Promise<Conversation[]> {
  const params = businessPlanId ? { business_plan_id: businessPlanId } : {};
  const response = await api.get(`/conversations/entrepreneur/${entrepreneurId}`, { params });
  return response.data.conversations;
}

export async function getConversation(conversationId: string): Promise<Conversation & { messages: Message[] }> {
  const response = await api.get(`/conversations/${conversationId}`);
  return response.data.conversation;
}

export async function createConversation(
  entrepreneurId: string,
  title?: string,
  businessPlanId?: string
): Promise<Conversation> {
  const response = await api.post(`/conversations/entrepreneur/${entrepreneurId}`, {
    title,
    business_plan_id: businessPlanId,
  });
  return response.data.conversation;
}

export async function updateConversationTitle(
  conversationId: string,
  title: string
): Promise<void> {
  await api.patch(`/conversations/${conversationId}`, { title });
}

export async function deleteConversation(conversationId: string): Promise<void> {
  await api.delete(`/conversations/${conversationId}`);
}

export async function getLatestConversation(entrepreneurId: string, businessPlanId?: string): Promise<Conversation | null> {
  const params = businessPlanId ? { business_plan_id: businessPlanId } : {};
  const response = await api.get(`/conversations/entrepreneur/${entrepreneurId}/latest`, { params });
  return response.data.conversation;
}

export default api;
