import type { ProjectRecord } from '../types/project'
import { apiRequest, getApiToken } from './backend'

const LOCAL_STORAGE_KEY = 'codesentra.imported_projects'

function readLocalProjects(): ProjectRecord[] {
  try {
    return JSON.parse(localStorage.getItem(LOCAL_STORAGE_KEY) || '[]') as ProjectRecord[]
  } catch {
    return []
  }
}

function writeLocalProjects(projects: ProjectRecord[]) {
  try {
    localStorage.setItem(LOCAL_STORAGE_KEY, JSON.stringify(projects))
  } catch {
    // The API remains authoritative for signed-in accounts.
  }
}

export async function saveProjectRecord(
  payload: Omit<ProjectRecord, 'id' | 'createdAt' | 'updatedAt'>
): Promise<{ success: boolean; data?: ProjectRecord; error?: string }> {
  try {
    if (getApiToken()) {
      const { userId: _userId, ...record } = payload
      return { success: true, data: await apiRequest<ProjectRecord>('/projects', { method: 'POST', body: JSON.stringify(record) }) }
    }
    const now = new Date().toISOString()
    const record = { ...payload, id: `local_${crypto.randomUUID()}`, createdAt: now, updatedAt: now }
    writeLocalProjects([record, ...readLocalProjects()])
    return { success: true, data: record }
  } catch (error) {
    return { success: false, error: error instanceof Error ? error.message : 'Could not save project.' }
  }
}

export async function listProjectRecords(
  userId: string
): Promise<{ success: boolean; data: ProjectRecord[]; error?: string; isLocalFallback: boolean }> {
  try {
    if (getApiToken()) {
      return { success: true, data: await apiRequest<ProjectRecord[]>('/projects'), isLocalFallback: false }
    }
    return { success: true, data: readLocalProjects().filter((project) => project.userId === userId), isLocalFallback: true }
  } catch (error) {
    return {
      success: false,
      data: [],
      error: error instanceof Error ? error.message : 'Could not load projects.',
      isLocalFallback: false,
    }
  }
}

export async function deleteProjectRecord(id: string): Promise<{ success: boolean; error?: string }> {
  try {
    if (getApiToken() && !id.startsWith('local_')) {
      await apiRequest<void>(`/projects/${encodeURIComponent(id)}`, { method: 'DELETE' })
    }
    writeLocalProjects(readLocalProjects().filter((project) => project.id !== id))
    return { success: true }
  } catch (error) {
    return { success: false, error: error instanceof Error ? error.message : 'Could not delete project.' }
  }
}

export async function uploadProjectArchive(
  file: File,
  _userId: string,
  projectId: string,
  variant: 'baseline' | 'target' = 'baseline'
): Promise<{ success: boolean; path?: string; error?: string; isLocalFallback: boolean }> {
  if (!getApiToken()) {
    return { success: true, path: `local-cache://${file.name}`, isLocalFallback: true }
  }
  const form = new FormData()
  form.append('file', file)
  try {
    const result = await apiRequest<{ path: string }>(
      `/archives?project_id=${encodeURIComponent(projectId)}&variant=${variant}`,
      { method: 'POST', body: form }
    )
    return { success: true, path: result.path, isLocalFallback: false }
  } catch (error) {
    return { success: false, error: error instanceof Error ? error.message : 'Archive upload failed.', isLocalFallback: false }
  }
}
