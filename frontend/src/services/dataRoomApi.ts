/**
 * Data Room API client.
 * Wraps the backend /api/v1/data-room/* endpoints.
 */

import axios from 'axios';

// Relative path → goes through Vite proxy. Override with VITE_API_URL only
// for a non-default backend host.
const BACKEND_URL = import.meta.env.VITE_API_URL || '';
const BASE = `${BACKEND_URL}/api/v1/data-room`;

export type DataRoomFile = {
  id: string;
  name: string;
  path: string;
  file_type: string;
  file_size: number;
  summary?: string | null;
  source: 'user_upload' | 'agent_generated' | string;
  extraction_status: string;
  created_at?: any;
  created_by?: string;
};

export type DataRoomFolder = {
  id: string;
  name: string;
  path: string;
  created_at?: any;
  created_by?: string;
};

export type DataRoomListing = {
  folder_path: string;
  folders: DataRoomFolder[];
  files: DataRoomFile[];
};

export async function listDataRoom(bpId: string, folderPath: string = '/'): Promise<DataRoomListing> {
  const r = await axios.get(`${BASE}/${bpId}/list`, { params: { folder_path: folderPath } });
  return r.data;
}

export async function uploadFile(
  bpId: string,
  file: File,
  parentPath: string = '/',
  createdBy: string = 'user',
): Promise<DataRoomFile> {
  const fd = new FormData();
  fd.append('file', file);
  fd.append('parent_path', parentPath);
  fd.append('created_by', createdBy);
  const r = await axios.post(`${BASE}/${bpId}/upload`, fd, {
    headers: { 'Content-Type': 'multipart/form-data' },
  });
  return r.data;
}

export async function createFolder(
  bpId: string,
  name: string,
  parentPath: string = '/',
): Promise<DataRoomFolder> {
  const r = await axios.post(`${BASE}/${bpId}/folders`, {
    name,
    parent_path: parentPath,
    created_by: 'user',
  });
  return r.data;
}

export async function deleteFolder(bpId: string, folderPath: string): Promise<void> {
  await axios.delete(`${BASE}/${bpId}/folders`, { params: { folder_path: folderPath } });
}

export async function deleteFile(bpId: string, filePath: string): Promise<void> {
  await axios.delete(`${BASE}/${bpId}/files`, { params: { file_path: filePath } });
}

export async function renameFolder(bpId: string, folderPath: string, newName: string): Promise<void> {
  await axios.patch(`${BASE}/${bpId}/folders/rename`, {
    folder_path: folderPath,
    new_name: newName,
  });
}

export async function renameFile(bpId: string, filePath: string, newName: string): Promise<void> {
  await axios.patch(`${BASE}/${bpId}/files/rename`, {
    file_path: filePath,
    new_name: newName,
  });
}

export async function moveFile(bpId: string, filePath: string, newParentPath: string): Promise<void> {
  await axios.patch(`${BASE}/${bpId}/files/move`, {
    file_path: filePath,
    new_parent_path: newParentPath,
  });
}

export function downloadUrl(bpId: string, filePath: string): string {
  return `${BASE}/${bpId}/download?file_path=${encodeURIComponent(filePath)}`;
}

export async function getMetadata(bpId: string, filePath: string): Promise<DataRoomFile> {
  const r = await axios.get(`${BASE}/${bpId}/metadata`, { params: { file_path: filePath } });
  return r.data;
}
