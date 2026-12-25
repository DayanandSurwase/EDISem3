import type { ChangesetAnalysis, GraphEdge, GraphNode, ImpactedEntity, RegressionTestCase } from '../types/analysis'
import type { LocalGitAnalysis, ProjectRecord } from '../types/project'

export function localGitAnalysisToChangeset(
  project: ProjectRecord,
  analysis: LocalGitAnalysis
): ChangesetAnalysis {
  const sourceExtensions = new Set(['.py', '.js', '.jsx', '.mjs', '.cjs', '.ts', '.tsx', '.go', '.java', '.kt', '.rs', '.rb', '.php', '.cs', '.cpp', '.cc', '.c', '.h', '.hpp'])
  const sourceFiles = analysis.changedFiles.filter((file) =>
    sourceExtensions.has(`.${file.path.split('.').pop()?.toLowerCase()}`) &&
    !/(^|\/)(test|tests|__tests__)(\/|$)|(^|\/)test_[^/]+\./i.test(file.path)
  )
  const riskScore = Math.round((analysis.defectRisk?.riskScore ?? 0) * 100)
  const risk = analysis.defectRisk?.riskLevel ?? 'low'
  const predictionById = new Map(analysis.mlPredictions?.predictions.map((item) => [item.test_id, item]) ?? [])
  const tests: RegressionTestCase[] = analysis.testCandidates.map((candidate, index) => {
    const id = `local-test-${index}`
    const related = candidate.relatedChangedPaths ?? sourceFiles.map((file) => file.path)
    const prediction = predictionById.get(candidate.testId)
    const confidence = prediction?.score ?? candidate.score
    const item: RegressionTestCase = {
      id,
      name: candidate.testId.split('/').pop() || candidate.testId,
      suite: 'Unit',
      filePath: candidate.testId,
      targetModule: related.join(', ') || 'Changed repository files',
      confidence,
      estimatedSec: 0,
      reason: candidate.impactType === 'direct_import' ? 'Static import match' : 'Path match',
      linkedEntities: related,
      historicalFailRate: 0,
      lastRunStatus: 'skipped',
      lastDurationSec: 0,
    }
    return item
  })

  const graphNodes: GraphNode[] = []
  const impactedEntities: ImpactedEntity[] = []
  const graphEdges: GraphEdge[] = []
  const sourceY = 160
  const testY = 470

  sourceFiles.forEach((file, index) => {
    const id = `source-${index}`
    const x = ((index + 1) * 960) / (sourceFiles.length + 1)
    graphNodes.push({
      id,
      label: file.path.split('/').pop() || file.path,
      sublabel: 'Changed source',
      layer: 'changed',
      x,
      y: sourceY,
      riskScore: 0,
      churn: file.additions + file.deletions,
      coveragePct: 0,
      filePath: file.path,
      description: `${file.status}: +${file.additions} / -${file.deletions} lines`,
    })
    impactedEntities.push({
      id,
      name: file.path.split('/').pop() || file.path,
      filePath: file.path,
      module: file.path.split('/').slice(0, -1).join('/') || '.',
      entityType: 'service',
      hopDistance: 0,
      layer: 'Changed Files',
      severity: risk,
      confidence: 1,
      reason: `Changed in ${analysis.baseRef} → ${analysis.targetRef}`,
      callPath: [file.path],
      coveredByTests: [],
      untestedBranches: 0,
    })
  })

  tests.forEach((test, index) => {
    const id = `test-node-${index}`
    const x = ((index + 1) * 960) / (tests.length + 1)
    graphNodes.push({
      id,
      label: test.name,
      sublabel: test.reason === 'Direct AST Call' ? 'Static import match' : 'Path match',
      layer: 'tests',
      x,
      y: testY,
      riskScore: 0,
      churn: 0,
      coveragePct: Math.round(test.confidence * 100),
      filePath: test.filePath,
      description: `${Math.round(test.confidence * 100)}% static match confidence. Test has not been run by CodeSentra.`,
    })
    impactedEntities.push({
      id,
      name: test.name,
      filePath: test.filePath,
      module: test.targetModule,
      entityType: 'service',
      hopDistance: 1,
      layer: 'Candidate Tests',
      severity: test.confidence >= 0.9 ? 'high' : 'medium',
      confidence: test.confidence,
      reason: test.reason,
      callPath: [...test.linkedEntities, test.filePath],
      coveredByTests: [test.filePath],
      untestedBranches: 0,
    })

    const candidate = analysis.testCandidates[index]
    const related = new Set(candidate.relatedChangedPaths ?? sourceFiles.map((file) => file.path))
    sourceFiles.forEach((file, sourceIndex) => {
      if (!related.has(file.path)) return
      graphEdges.push({ id: `edge-${sourceIndex}-${index}`, from: `source-${sourceIndex}`, to: id, kind: 'verifies', weight: test.confidence })
    })
  })

  const diffFiles: ChangesetAnalysis['diffFiles'] = analysis.changedFiles.map((file, index) => ({
    id: `diff-${index}`,
    path: file.path,
    module: file.path.split('/').slice(0, -1).join('/') || '.',
    language: file.path.split('.').pop() || 'unknown',
    status: file.status === 'added' || file.status === 'untracked' ? 'added' : file.status === 'deleted' ? 'deleted' : 'modified',
    additions: file.additions,
    deletions: file.deletions,
    // The model estimates change-level risk; it does not provide file-level scores.
    riskScore: 0,
    riskLevel: 'low',
    symbols: [],
    lines: file.diffLines ?? [],
  }))

  const now = new Date().toISOString()
  const recent = [{ label: analysis.headSha.slice(0, 12) || 'Current worktree', score: riskScore, defectsPrevented: 0 }]

  return {
    dataSource: 'local_git',
    riskModel: analysis.defectRisk?.modelUsed,
    id: project.id,
    prNumber: 'Local analysis',
    title: `${analysis.repository}: ${analysis.baseRef} → ${analysis.targetRef}`,
    branch: analysis.branch,
    baseBranch: analysis.baseRef,
    commitSha: analysis.headSha.slice(0, 12),
    author: project.name,
    authorRole: 'Local repository',
    timestamp: now,
    repo: analysis.repository,
    aiSummary: `Repository analysis found ${analysis.summary.changedFiles} changed files (${analysis.summary.changedSourceFiles} source files), +${analysis.summary.linesAdded}/-${analysis.summary.linesDeleted} lines, and ${analysis.summary.impactedTestFiles} candidate test files. Test execution is shown separately after an explicit run.`,
    overallRiskScore: riskScore,
    overallRiskLevel: risk,
    totalRepoTests: analysis.summary.testFilesFound,
    fullSuiteMinutes: 0,
    recommendedThreshold: 0.5,
    predictedDefectCapturePct: 0,
    diffFiles,
    impactedEntities,
    graphNodes,
    graphEdges,
    riskFactors: [],
    mitigations: [],
    riskHistory: recent,
    tests,
  }
}
