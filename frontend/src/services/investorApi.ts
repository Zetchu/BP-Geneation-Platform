/**
 * Investor API client.
 *
 * Wraps `/api/v1/investors/*` and `/api/v1/business-plans/{id}/visibility`.
 * Same axios instance as the entrepreneur side — relative paths so the Vite
 * proxy / Cloudflare tunnel transports cleanly.
 */

import axios from 'axios';
import { attachAuthRedirect } from '../lib/authRedirect';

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

export type Visibility = 'private' | 'followship' | 'public';

export interface Investor {
  id: string;
  name: string;
  email?: string | null;
  firm?: string | null;
  thesis_md?: string | null;
  created_at?: string;
  updated_at?: string;
  following_count?: number;
  follows?: Array<{
    entrepreneur_id: string;
    entrepreneur_name: string;
    company?: string | null;
    status: 'pending' | 'active' | 'denied';
    source: 'investor_request' | 'entrepreneur_invite';
    requested_at?: string | null;
    accepted_at?: string | null;
  }>;
}

export interface VisibleBP {
  id: string;
  title: string;
  status: string;
  visibility: Visibility;
  updated_at?: string | null;
  entrepreneur_id: string;
  entrepreneur_name: string;
  company?: string | null;
  industry?: string | null;
}

// ─── Investor profile ──────────────────────────────────────────────

export async function listInvestors(): Promise<Investor[]> {
  const r = await api.get('/investors');
  return r.data.investors;
}

export async function getInvestor(investorId: string): Promise<Investor> {
  const r = await api.get(`/investors/${investorId}`);
  return r.data;
}

export async function createInvestor(payload: {
  name: string;
  email?: string;
  firm?: string;
  thesis_md?: string;
}): Promise<Investor> {
  const r = await api.post('/investors', payload);
  return r.data;
}

export async function updateInvestor(
  investorId: string,
  payload: Partial<Pick<Investor, 'name' | 'email' | 'firm' | 'thesis_md'>>,
): Promise<Investor> {
  const r = await api.patch(`/investors/${investorId}`, payload);
  return r.data;
}

export async function deleteInvestor(investorId: string): Promise<void> {
  await api.delete(`/investors/${investorId}`);
}

// ─── Investor's visible BP feed ────────────────────────────────────

export async function listVisibleBPs(
  investorId: string,
  opts: { limit?: number; offset?: number } = {},
): Promise<{ count: number; bps: VisibleBP[] }> {
  const r = await api.get(`/investors/${investorId}/visible-bps`, {
    params: opts,
  });
  return { count: r.data.count, bps: r.data.bps };
}

export async function getVisibleBP(investorId: string, bpId: string) {
  const r = await api.get(`/investors/${investorId}/bps/${bpId}`);
  return r.data;
}

// ─── Hybrid RAG search ─────────────────────────────────────────────

export interface RAGHit {
  bp_id: string;
  title: string;
  entrepreneur_name?: string | null;
  company?: string | null;
  industry?: string | null;
  match_card_title?: string | null;
  match_card_tab?: string | null;
  match_snippet?: string | null;
  match_score: number;
  rerank_score?: number | null;
  rerank_rationale?: string | null;
}

export interface RAGSearchResult {
  query: string;
  parsed: { tag_filters: Record<string, string[]>; residual: string };
  candidates_count: number;
  results: RAGHit[];
}

export async function ragSearch(
  investorId: string,
  query: string,
  topK = 10,
): Promise<RAGSearchResult> {
  const r = await api.post(`/investors/${investorId}/search`, {
    query,
    top_k: topK,
  });
  return r.data;
}

// ─── Transform / artefacts ─────────────────────────────────────────

export interface TemplateInfo {
  id: string;
  label: string;
  description: string;
  extension: string;
}

export interface Artefact {
  id: string;
  template_id: string;
  template_label: string;
  filename: string;
  title: string;
  mime: string;
  size: number;
  created_at: string;
  bp_id?: string | null;
  bp_title?: string | null;
  /** Founder behind the source BP. An investor's artefacts span many
   *  companies, so the plan title alone doesn't say whose deal it is. */
  entrepreneur_id?: string | null;
  entrepreneur_name?: string | null;
  company?: string | null;
}

export async function listTemplates(): Promise<TemplateInfo[]> {
  const r = await api.get('/investor-templates');
  return r.data.templates;
}

export async function transformBP(
  investorId: string,
  bpId: string,
  templateId: string,
): Promise<Artefact> {
  const r = await api.post(`/investors/${investorId}/bps/${bpId}/transform`, {
    template_id: templateId,
  });
  return r.data;
}

export async function listArtefacts(
  investorId: string,
): Promise<{ count: number; artefacts: Artefact[] }> {
  const r = await api.get(`/investors/${investorId}/artefacts`);
  return { count: r.data.count, artefacts: r.data.artefacts };
}

export async function downloadArtefact(
  investorId: string,
  artefactId: string,
  filename: string,
): Promise<void> {
  const r = await api.get(
    `/investors/${investorId}/artefacts/${artefactId}/download`,
    { responseType: 'blob' },
  );
  const url = URL.createObjectURL(r.data);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

export async function deleteArtefact(
  investorId: string,
  artefactId: string,
): Promise<void> {
  await api.delete(`/investors/${investorId}/artefacts/${artefactId}`);
}

// ─── Investor storage (Phase 3 — agentic enhancements) ───────────

export type StorageKind = 'template' | 'methodology' | 'reference' | 'artefact' | 'unclassified';

export interface StorageFile {
  id: string;
  name: string;
  file_type: string;
  file_size: number;
  kind: StorageKind;
  manual_kind: boolean;
  classification_confidence?: number | null;
  classification_rationale?: string | null;
  markdown_summary?: string | null;
  extraction_status: string;
  source: string;
  created_by?: string | null;
  created_at: string;
  updated_at?: string | null;
}

export async function listStorageFiles(
  investorId: string,
  kind?: StorageKind,
): Promise<{ count: number; files: StorageFile[] }> {
  const r = await api.get(`/investors/${investorId}/storage`, {
    params: kind ? { kind } : {},
  });
  return { count: r.data.count, files: r.data.files };
}

export async function uploadStorageFile(
  investorId: string,
  file: File,
  kind: StorageKind = 'unclassified',
): Promise<StorageFile> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('kind', kind);
  const r = await api.post(`/investors/${investorId}/storage`, fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return r.data;
}

export async function setStorageFileKind(
  investorId: string,
  fileId: string,
  kind: StorageKind,
): Promise<void> {
  await api.patch(`/investors/${investorId}/storage/${fileId}`, { kind });
}

export async function deleteStorageFile(
  investorId: string,
  fileId: string,
): Promise<void> {
  await api.delete(`/investors/${investorId}/storage/${fileId}`);
}

export async function reclassifyStorageFile(
  investorId: string,
  fileId: string,
): Promise<{ kind: StorageKind; confidence: number; rationale: string }> {
  const r = await api.post(`/investors/${investorId}/storage/${fileId}/classify`);
  return r.data;
}

export async function downloadStorageFileBlob(
  investorId: string,
  fileId: string,
  filename: string,
): Promise<void> {
  const r = await api.get(
    `/investors/${investorId}/storage/${fileId}/download`,
    { responseType: 'blob' },
  );
  const url = URL.createObjectURL(r.data);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// ─── Browseable entrepreneurs (Phase 5) ───────────────────────────

export interface DiscoverableEntrepreneur {
  id: string;
  name: string;
  company?: string | null;
  industry?: string | null;
  description?: string | null;
  bp_count: number;
  public_bp_count: number;
  follow_status?: 'pending' | 'active' | 'denied' | null;
}

export async function discoverEntrepreneurs(opts: {
  limit?: number;
  offset?: number;
} = {}): Promise<{ count: number; entrepreneurs: DiscoverableEntrepreneur[] }> {
  const r = await api.get('/entrepreneurs/discover', { params: opts });
  return { count: r.data.count, entrepreneurs: r.data.entrepreneurs };
}

export interface EntrepreneurProfileBP {
  id: string;
  title: string;
  teaser_md?: string | null;
  visibility: 'private' | 'followship' | 'public';
  tags: { namespace: string; value: string }[];
  updated_at?: string | null;
  can_open: boolean;
  locked_reason: 'private' | 'followship_no_follow' | null;
}

export interface EntrepreneurProfile {
  id: string;
  name: string;
  company?: string | null;
  industry?: string | null;
  description?: string | null;
  discoverable: boolean;
  follow_status: 'pending' | 'active' | 'denied' | null;
  bps: EntrepreneurProfileBP[];
}

export async function getEntrepreneurProfile(
  entrepreneurId: string,
): Promise<EntrepreneurProfile> {
  const r = await api.get(`/entrepreneurs/${entrepreneurId}/profile`);
  return r.data;
}

// ─── Saved searches ───────────────────────────────────────────────

export interface SavedSearch {
  id: string;
  name: string;
  query: string;
  created_at: string;
}

export async function listSavedSearches(
  investorId: string,
): Promise<{ count: number; saved: SavedSearch[] }> {
  const r = await api.get(`/investors/${investorId}/saved-searches`);
  return { count: r.data.count, saved: r.data.saved };
}

export async function saveSearch(
  investorId: string,
  name: string,
  query: string,
): Promise<SavedSearch> {
  const r = await api.post(`/investors/${investorId}/saved-searches`, {
    name,
    query,
  });
  return r.data;
}

export async function deleteSavedSearch(
  investorId: string,
  searchId: string,
): Promise<void> {
  await api.delete(`/investors/${investorId}/saved-searches/${searchId}`);
}

// ─── BP visibility (entrepreneur-side) ─────────────────────────────

export async function getBPVisibility(
  bpId: string,
): Promise<{ bp_id: string; visibility: Visibility }> {
  const r = await api.get(`/business-plans/${bpId}/visibility`);
  return r.data;
}

export async function setBPVisibility(
  bpId: string,
  tier: Visibility,
): Promise<{ id: string; visibility: Visibility; updated_at: string }> {
  const r = await api.patch(`/business-plans/${bpId}/visibility`, { tier });
  return r.data;
}

// ─── Follow flow ───────────────────────────────────────────────────

export type FollowStatus = 'pending' | 'active' | 'denied';
export type FollowSource = 'investor_request' | 'entrepreneur_invite';

export interface FollowEdge {
  status: FollowStatus;
  source: FollowSource | null;
  message?: string | null;
  requested_at?: string | null;
  accepted_at?: string | null;
}

export interface PendingFollowRequest {
  investor_id: string;
  investor_name: string;
  firm?: string | null;
  email?: string | null;
  thesis_md?: string | null;
  message?: string | null;
  requested_at?: string | null;
}

export interface ActiveFollower {
  investor_id: string;
  investor_name: string;
  firm?: string | null;
  email?: string | null;
  source: FollowSource | null;
  accepted_at?: string | null;
}

export interface FollowForInvestor {
  entrepreneur_id: string;
  entrepreneur_name: string;
  company?: string | null;
  status: FollowStatus;
  source: FollowSource | null;
  requested_at?: string | null;
  accepted_at?: string | null;
}

// A) investor-initiated request
export async function requestFollow(
  investorId: string,
  entrepreneurId: string,
  message?: string,
): Promise<FollowEdge> {
  const r = await api.post(
    `/investors/${investorId}/follows/${entrepreneurId}`,
    { message: message ?? null },
  );
  return r.data;
}

export async function acceptFollow(
  entrepreneurId: string,
  investorId: string,
): Promise<FollowEdge> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/follow-requests/${investorId}/accept`,
  );
  return r.data;
}

export async function denyFollow(
  entrepreneurId: string,
  investorId: string,
): Promise<FollowEdge> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/follow-requests/${investorId}/deny`,
  );
  return r.data;
}

export async function revokeFollow(
  entrepreneurId: string,
  investorId: string,
): Promise<FollowEdge> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/active-followers/${investorId}/revoke`,
  );
  return r.data;
}

// B) entrepreneur-initiated invite (auto-active)
export async function inviteInvestor(
  entrepreneurId: string,
  investorId: string,
  message?: string,
): Promise<FollowEdge> {
  const r = await api.post(
    `/entrepreneurs/${entrepreneurId}/invitations/${investorId}`,
    { message: message ?? null },
  );
  return r.data;
}

export async function listPendingFollowRequests(
  entrepreneurId: string,
): Promise<{ count: number; requests: PendingFollowRequest[] }> {
  const r = await api.get(
    `/entrepreneurs/${entrepreneurId}/follow-requests`,
  );
  return { count: r.data.count, requests: r.data.requests };
}

export async function listActiveFollowers(
  entrepreneurId: string,
): Promise<{ count: number; followers: ActiveFollower[] }> {
  const r = await api.get(
    `/entrepreneurs/${entrepreneurId}/active-followers`,
  );
  return { count: r.data.count, followers: r.data.followers };
}

export async function listFollowsForInvestor(
  investorId: string,
  status?: FollowStatus,
): Promise<{ count: number; follows: FollowForInvestor[] }> {
  const r = await api.get(`/investors/${investorId}/follows`, {
    params: status ? { status } : {},
  });
  return { count: r.data.count, follows: r.data.follows };
}
