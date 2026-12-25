import type { LocalGitAnalysis, ProjectRecord } from '../types/project'
import { apiRequest, getApiToken } from './backend'

export async function registerLocalRepository(input: {
  repositoryPath: string
  baseRef?: string
  targetRef?: string
}): Promise<ProjectRecord> {
  if (!getApiToken()) throw new Error('Sign in to track a local repository.')
  return apiRequest<ProjectRecord>('/projects/local-git', {
    method: 'POST',
    body: JSON.stringify(input),
  })
}

export async function analyzeLocalRepository(
  projectId: string,
  refs?: { baseRef?: string; targetRef?: string }
): Promise<LocalGitAnalysis> {
  if (!getApiToken()) throw new Error('Sign in to analyze a local repository.')
  const analysis = await apiRequest<LocalGitAnalysis>(`/projects/${encodeURIComponent(projectId)}/local-git/analyze`, {
    method: 'POST',
    body: JSON.stringify(refs ?? {}),
  })
  const changedModulePaths = analysis.changedFiles
    .filter((file) => !/(^|\/)(test|tests|__tests__)(\/|$)|(^|\/)test_[^/]+\./i.test(file.path))
    .map((file) => file.path)
  const common = {
    changed_files_count: analysis.summary.changedFiles,
    lines_added: analysis.summary.linesAdded,
    lines_deleted: analysis.summary.linesDeleted,
    changed_module_paths: changedModulePaths,
  }
  const [testSelection, defectRisk] = await Promise.all([
    analysis.testCandidates.length
      ? apiRequest<{
          model_used: string
          predictions: Array<{ test_id: string; score: number; selected: boolean; confidence: string }>
          data_limitations: string[]
        }>('/ml/predict', {
          method: 'POST',
          body: JSON.stringify({
            target: 'regression',
            candidates: analysis.testCandidates.map((candidate) => ({
              ...common,
              test_id: candidate.testId,
              static_import_overlap_pct: candidate.score * 100,
            })),
          }),
        })
      : Promise.resolve(null),
    apiRequest<{
      model_used: string
      predictions: Array<{ risk_score: number; risk_level: 'low' | 'medium' | 'high' }>
      data_limitations: string[]
    }>('/ml/risk', {
      method: 'POST',
      body: JSON.stringify({
        commits: [{
          commit_id: analysis.headSha,
          nfiles: analysis.summary.changedFiles,
          la: analysis.summary.linesAdded,
          ld: analysis.summary.linesDeleted,
          hunks: Math.max(1, analysis.summary.changedFiles),
          ndirs: new Set(analysis.changedFiles.map((file) => file.path.split('/').slice(0, -1).join('/'))).size,
          nexts: new Set(analysis.changedFiles.map((file) => file.path.split('.').pop())).size,
          test_ratio: analysis.summary.changedFiles
            ? analysis.changedFiles.filter((file) => /(^|\/)(test|tests|__tests__)(\/|$)|(^|\/)test_[^/]+\./i.test(file.path)).length / analysis.summary.changedFiles
            : 0,
        }],
      }),
    }),
  ])

  return {
    ...analysis,
    mlPredictions: testSelection ? {
      modelUsed: testSelection.model_used,
      predictions: testSelection.predictions,
      dataLimitations: testSelection.data_limitations,
    } : undefined,
    defectRisk: {
      modelUsed: defectRisk.model_used,
      riskScore: defectRisk.predictions[0]?.risk_score ?? 0,
      riskLevel: defectRisk.predictions[0]?.risk_level ?? 'low',
      dataLimitations: defectRisk.data_limitations,
    },
  }
}

export async function getLocalRepositoryStatus(projectId: string) {
  if (!getApiToken()) throw new Error('Sign in to inspect a local repository.')
  return apiRequest<{
    projectId: string
    repositoryPath: string
    branch: string
    headSha: string
    workingTreeStatus: string[]
    changedFilesCount: number
    recentCommitsSinceBase: Array<{ sha: string; message: string }>
  }>(`/projects/${encodeURIComponent(projectId)}/local-git/status`)
}

export interface LocalTestRunResult {
  status: 'passed' | 'failed' | 'timeout'
  returnCode: number | null
  durationSeconds: number
  testPaths: string[]
  summary: string
  counts: { passed: number; failed: number; skipped: number }
  stdout: string
  stderr: string
}

export async function runLocalRepositoryTests(
  projectId: string,
  testPaths: string[]
): Promise<LocalTestRunResult> {
  if (!getApiToken()) throw new Error('Sign in to run tests for a local repository.')
  return apiRequest<LocalTestRunResult>(`/projects/${encodeURIComponent(projectId)}/local-git/tests`, {
    method: 'POST',
    body: JSON.stringify({ testPaths }),
  })
}
