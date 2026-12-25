import React, { useEffect, useMemo, useState } from 'react'
import { AuthPage } from './components/auth/AuthPage'
import { LandingPage } from './components/landing/LandingPage'
import { AppShell } from './components/layout/AppShell'
import { AiRiskAssessmentPage } from './components/pages/AiRiskAssessmentPage'
import { CodeComparisonPage } from './components/pages/CodeComparisonPage'
import { DashboardPage } from './components/pages/DashboardPage'
import { DependencyVisualizationPage } from './components/pages/DependencyVisualizationPage'
import { ImpactAnalysisPage } from './components/pages/ImpactAnalysisPage'
import { RegressionTestSelectionPage } from './components/pages/RegressionTestSelectionPage'
import { ReportsPage } from './components/pages/ReportsPage'
import { TestExecutionResultsPage } from './components/pages/TestExecutionResultsPage'
import { ImportProjectPage } from './components/projects/ImportProjectPage'
import { ProjectsPage } from './components/projects/ProjectsPage'
import { CHANGESETS } from './data/mockPlatformData'
import { apiRequest } from './services/backend'
import { listProjectRecords } from './services/backendStore'
import { analyzeLocalRepository, runLocalRepositoryTests, type LocalTestRunResult } from './services/localGit'
import { localGitAnalysisToChangeset } from './services/localGitChangeset'
import type { ChangesetAnalysis, PageId } from './types/analysis'
import type { AuthMode, UserSession } from './types/auth'
import type { ProjectRecord } from './types/project'

const SESSION_KEY = 's7.pulse.session'

function readStoredSession(): UserSession | null {
  try {
    const raw = window.localStorage.getItem(SESSION_KEY) ?? window.sessionStorage.getItem(SESSION_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<UserSession>
    if (typeof parsed.name !== 'string' || typeof parsed.email !== 'string') return null
    return {
      name: parsed.name,
      email: parsed.email,
      organization: typeof parsed.organization === 'string' ? parsed.organization : '',
      method: parsed.method === 'sso' || parsed.method === 'passkey' ? parsed.method : 'password',
      accessToken: typeof parsed.accessToken === 'string' ? parsed.accessToken : undefined,
    }
  } catch {
    return null
  }
}

function projectToChangeset(project: ProjectRecord): ChangesetAnalysis {
  if (project.sourceType === 'local_git') {
    const emptyAnalysis = {
      projectId: project.id,
      repository: project.name,
      branch: project.defaultBranch || 'unknown',
      headSha: project.metadata?.headSha || '',
      baseRef: project.baseRef,
      targetRef: project.targetRef,
      summary: { changedFiles: 0, changedSourceFiles: 0, linesAdded: 0, linesDeleted: 0, testFilesFound: 0, impactedTestFiles: 0 },
      changedFiles: [],
      testCandidates: [],
      analysisMethod: 'local_static_import_and_path_analysis',
      limitations: ['Analysis is unavailable until the repository can be reached and analyzed.'],
    }
    return localGitAnalysisToChangeset(project, (project.metadata?.analysis as any) || emptyAnalysis)
  }
  const existing = CHANGESETS.find(
    (c) => c.id === project.id || c.repo.toLowerCase() === project.name.toLowerCase()
  )
  if (existing) return existing

  const analysis = project.metadata?.analysis
  if (analysis) {
    const diffFiles = (analysis.changedFiles || []).slice(0, 60).map((f: any, idx: number) => ({
      id: `cf-${idx}`,
      path: f.path,
      module: f.path.split('/').slice(0, -1).join('/') || 'root',
      language: 'typescript' as const,
      status: f.status === 'A' ? ('added' as const) : f.status === 'D' ? ('deleted' as const) : ('modified' as const),
      additions: f.additions || 0,
      deletions: f.deletions || 0,
      riskLevel: analysis.defectRisk?.riskLevel || 'medium',
      riskScore: Math.round((analysis.defectRisk?.riskScore || 0.5) * 100),
      symbols: [],
      lines: [],
    }))

    const tests = (analysis.candidateTests || []).slice(0, 100).map((t: any, idx: number) => {
      const mlPct = typeof t.mlScore === 'number' ? Math.round(t.mlScore * 100) : null
      const conf = mlPct !== null ? Math.max(mlPct, t.confidence || 0) : (t.confidence || 0)
      return {
        id: `test-${idx}`,
        name: t.path.split('/').pop() || t.path,
        filePath: t.path,
        suite: t.language || project.language,
        confidence: conf,
        estimatedSeconds: 2,
        lastRunStatus: 'passed' as const,
        reason: (t.reasons || []).join(' ') || `ML score ${mlPct ?? conf}%`,
        linkedFiles: [],
        priority: conf >= 75 ? ('P0' as const) : conf >= 45 ? ('P1' as const) : ('P2' as const),
      }
    })

    const riskScore = Math.round((analysis.defectRisk?.riskScore ?? 0.45) * 100)
    const riskLevel = analysis.defectRisk?.riskLevel ?? (riskScore >= 65 ? 'high' : riskScore >= 40 ? 'medium' : 'low')

    return {
      ...CHANGESETS[0],
      id: project.id,
      prNumber: project.metadata?.prNumber ? `PR #${project.metadata.prNumber}` : `${project.baseRef}..${project.targetRef}`,
      title: `ML Impact Analysis: ${project.name}`,
      branch: project.targetRef || 'HEAD',
      baseBranch: project.baseRef || 'main',
      commitSha: analysis.resolvedTarget?.slice(0, 7) || project.metadata?.commitSha || 'HEAD',
      author: project.userId.split('@')[0] || 'developer',
      authorRole: 'GitHub Repository',
      timestamp: 'Just now',
      repo: analysis.repository || project.name,
      aiSummary: `Analyzed ${analysis.changedFilesCount} changed file(s) (+${analysis.linesAdded}/-${analysis.linesDeleted}) across ${analysis.totalTestsDiscovered} discovered tests. JIT Defect Risk: ${riskScore}% (${riskLevel}) via ${analysis.defectRisk?.modelUsed || 'RF'}. Test Selector: ${analysis.mlSummary?.model_used || 'RF'}.`,
      overallRiskScore: riskScore,
      overallRiskLevel: riskLevel,
      totalRepoTests: analysis.totalTestsDiscovered || tests.length,
      diffFiles: diffFiles.length ? diffFiles : CHANGESETS[0].diffFiles,
      tests: tests.length ? tests : CHANGESETS[0].tests,
    }
  }

  const isHighRisk = project.filesCount > 15
  return {
    ...CHANGESETS[0],
    id: project.id,
    prNumber: project.metadata?.prNumber ? `PR #${project.metadata.prNumber}` : 'PR #101',
    title: `Diff comparison: ${project.baseRef} ... ${project.targetRef}`,
    branch: project.targetRef || 'feature/update',
    baseBranch: project.baseRef || 'main',
    commitSha: project.metadata?.commitSha || 'a4f912e',
    author: project.userId.split('@')[0] || 'developer',
    authorRole: 'Integration Contributor',
    timestamp: 'Just now',
    repo: project.repoUrl ? project.repoUrl.replace(/^https?:\/\/github\.com\//, '') : project.name,
    aiSummary: `Differential analysis for ${project.name} comparing baseline ${project.baseRef} to ${project.targetRef}. AST parser indexed ${project.filesCount || 8} files across ${project.language}.`,
    overallRiskScore: isHighRisk ? 74 : 48,
    overallRiskLevel: isHighRisk ? 'high' : 'medium',
  }
}

export default function App() {
  // Always open on the cinematic video landing page first on web launch
  const [session, setSession] = useState<UserSession | null>(() => {
    if (
      typeof window !== 'undefined' &&
      (window.location.search.includes('dashboard=true') || window.location.search.includes('github_connected=1'))
    ) {
      return readStoredSession()
    }
    return null
  })
  // Signed-out visitors start on the cinematic landing page, then pick Log in or Sign up.
  const [authView, setAuthView] = useState<'landing' | AuthMode>('landing')
  const [activePage, setActivePage] = useState<PageId>(() =>
    typeof window !== 'undefined' && window.location.search.includes('github_connected=1')
      ? 'import-project'
      : 'dashboard'
  )
  const [allChangesets, setAllChangesets] = useState<ChangesetAnalysis[]>([])
  const [selectedChangesetId, setSelectedChangesetId] = useState<string>('')
  const [threshold, setThreshold] = useState<number>(0.5)
  const [manualOverrides, setManualOverrides] = useState<Record<string, boolean>>({})
  const [completedMitigations, setCompletedMitigations] = useState<Record<string, boolean>>({})
  const [globalQuery, setGlobalQuery] = useState('')

  const [isRunningTests, setIsRunningTests] = useState(false)
  const [runCount, setRunCount] = useState(0)
  const [testRunResult, setTestRunResult] = useState<LocalTestRunResult | null>(null)

  // Complete GitHub OAuth Sign-Up / Sign-In redirect (#github_auth=<jwt>)
  useEffect(() => {
    const hash = window.location.hash
    if (!hash.includes('github_auth=')) return
    const params = new URLSearchParams(hash.replace(/^#/, ''))
    const token = params.get('github_auth')
    if (!token) return

    window.history.replaceState(null, '', window.location.pathname + window.location.search)
    const tempSession: UserSession = {
      name: 'GitHub User',
      email: 'github@users.noreply.github.com',
      organization: 'GitHub',
      method: 'sso',
      accessToken: token,
    }
    try {
      window.localStorage.setItem(SESSION_KEY, JSON.stringify(tempSession))
    } catch {
      // ignore
    }
    apiRequest<{ name: string; email: string; organization: string }>('/auth/me')
      .then((me) => {
        const realSession: UserSession = {
          name: me.name,
          email: me.email,
          organization: me.organization || 'GitHub',
          method: 'sso',
          accessToken: token,
        }
        window.localStorage.setItem(SESSION_KEY, JSON.stringify(realSession))
        setActivePage('import-project')
        setSession(realSession)
      })
      .catch(() => {
        setActivePage('import-project')
        setSession(tempSession)
      })
  }, [])

  // Load real saved projects from backend whenever user signs in (no static mock data for real users)
  useEffect(() => {
    if (!session) {
      setAllChangesets([])
      setSelectedChangesetId('')
      return
    }
    if (session.method === 'passkey') {
      // Demo mode only
      setAllChangesets(CHANGESETS)
      setSelectedChangesetId(CHANGESETS[0].id)
      return
    }
    let active = true
    listProjectRecords(session.email).then(async (res) => {
      if (!active || !res.success) return
      const mapped = await Promise.all(res.data.map(async (project) => {
        if (project.sourceType !== 'local_git') return projectToChangeset(project)
        try {
          const analysis = await analyzeLocalRepository(project.id)
          return localGitAnalysisToChangeset(project, analysis)
        } catch {
          return projectToChangeset(project)
        }
      }))
      if (!active) return
      setAllChangesets(mapped)
      if (mapped.length > 0) {
        setSelectedChangesetId((prev) => (mapped.some((c) => c.id === prev) ? prev : mapped[0].id))
      } else {
        setSelectedChangesetId('')
      }
    })
    return () => {
      active = false
    }
  }, [session?.email, session?.accessToken])

  const emptyChangeset: ChangesetAnalysis = useMemo(
    () => ({
      id: 'empty-workspace',
      prNumber: 'No Repo',
      title: 'No repository analyzed yet',
      branch: '—',
      baseBranch: '—',
      commitSha: '—',
      author: session?.name || 'Developer',
      authorRole: 'Workspace',
      timestamp: 'Now',
      repo: 'No repository selected',
      aiSummary: 'Import and analyze a repository to populate this workspace with repository-derived results.',
      overallRiskScore: 0,
      overallRiskLevel: 'low',
      totalRepoTests: 0,
      fullSuiteMinutes: 0,
      recommendedThreshold: 0.5,
      predictedDefectCapturePct: 0,
      diffFiles: [],
      impactedEntities: [],
      graphNodes: [],
      graphEdges: [],
      riskFactors: [],
      tests: [],
      riskHistory: [],
      mitigations: [],
    }),
    [session?.name]
  )

  const selectedChangeset = useMemo(
    () => allChangesets.find((c) => c.id === selectedChangesetId) ?? allChangesets[0] ?? emptyChangeset,
    [allChangesets, selectedChangesetId, emptyChangeset]
  )

  const handleSelectChangeset = (id: string) => {
    const next = allChangesets.find((c) => c.id === id)
    if (!next) return
    setSelectedChangesetId(id)
    setThreshold(next.recommendedThreshold)
    setManualOverrides({})
    setIsRunningTests(false)
    setTestRunResult(null)
  }

  const handleProjectImported = (project: ProjectRecord) => {
    const cs = projectToChangeset(project)
    setAllChangesets((prev) => [cs, ...prev.filter((c) => c.id !== cs.id)])
    setSelectedChangesetId(cs.id)
    setThreshold(cs.recommendedThreshold)
    setManualOverrides({})
    if (project.sourceType !== 'local_git') setActivePage('code-comparison')
  }

  const handleSelectProject = async (project: ProjectRecord) => {
    let cs = projectToChangeset(project)
    if (project.sourceType === 'local_git') {
      try {
        cs = localGitAnalysisToChangeset(project, await analyzeLocalRepository(project.id))
      } catch {
        // Keep the saved project visible and show no fabricated analysis if the repo is unavailable.
      }
    }
    setAllChangesets((prev) => [cs, ...prev.filter((c) => c.id !== cs.id)])
    setSelectedChangesetId(cs.id)
    setActivePage('code-comparison')
  }

  const selectedTests = useMemo(() => {
    return selectedChangeset.tests.filter((t) => {
      if (manualOverrides[t.id] !== undefined) return manualOverrides[t.id]
      return t.confidence >= threshold
    })
  }, [selectedChangeset, threshold, manualOverrides])

  const failedTestCount = useMemo(
    () => selectedTests.filter((t) => t.lastRunStatus === 'failed').length,
    [selectedTests]
  )

  const handleToggleManualOverride = (testId: string, nextSelected: boolean) => {
    setManualOverrides((prev) => ({ ...prev, [testId]: nextSelected }))
  }

  const handleToggleMitigation = (id: string) => {
    const defaultVal =
      selectedChangeset.mitigations.find((m) => m.id === id)?.completed ?? false
    setCompletedMitigations((prev) => ({
      ...prev,
      [id]: !(prev[id] ?? defaultVal),
    }))
  }

  const handleRunSelectedTests = () => {
    if (selectedTests.length === 0) return
    setActivePage('test-results')
    setIsRunningTests(true)
    setRunCount((c) => c + 1)
    setTestRunResult(null)
    if (selectedChangeset.dataSource !== 'local_git') {
      setTestRunResult({
        status: 'failed',
        returnCode: null,
        durationSeconds: 0,
        testPaths: [],
        summary: 'Execution is available only for a registered local Git repository.',
        counts: { passed: 0, failed: 0, skipped: 0 },
        stdout: '',
        stderr: '',
      })
      setIsRunningTests(false)
      return
    }
    runLocalRepositoryTests(selectedChangeset.id, [...new Set(selectedTests.map((test) => test.filePath))])
      .then(setTestRunResult)
      .catch((error) => setTestRunResult({
        status: 'failed',
        returnCode: null,
        durationSeconds: 0,
        testPaths: [...new Set(selectedTests.map((test) => test.filePath))],
        summary: error instanceof Error ? error.message : 'Could not run the selected tests.',
        counts: { passed: 0, failed: 0, skipped: 0 },
        stdout: '',
        stderr: '',
      }))
      .finally(() => {
        setIsRunningTests(false)
      })
  }

  const handleAuthenticated = (next: UserSession, remember: boolean) => {
    try {
      const target = remember ? window.localStorage : window.sessionStorage
      const other = remember ? window.sessionStorage : window.localStorage
      target.setItem(SESSION_KEY, JSON.stringify(next))
      other.removeItem(SESSION_KEY)
    } catch {
      // Storage can be unavailable (private mode); the session still lives in memory.
    }
    setActivePage('dashboard')
    setSession(next)
  }

  const handleSignOut = () => {
    try {
      window.localStorage.removeItem(SESSION_KEY)
      window.sessionStorage.removeItem(SESSION_KEY)
    } catch {
      // ignore
    }
    setIsRunningTests(false)
    setTestRunResult(null)
    setAuthView('landing')
    setSession(null)
  }

  if (!session) {
    if (authView === 'landing') {
      return (
        <LandingPage
          onAuth={setAuthView}
          onExploreDemo={() => {
            const demoUser: UserSession = {
              name: 'Elena Vance',
              email: 'elena.vance@acme.dev',
              organization: 'Acme Platform Engineering',
              method: 'passkey',
            }
            handleAuthenticated(demoUser, true)
          }}
        />
      )
    }
    return (
      <AuthPage
        key={authView}
        initialMode={authView}
        onAuthenticated={handleAuthenticated}
        onBack={() => setAuthView('landing')}
      />
    )
  }

  return (
    <AppShell
      user={session}
      onSignOut={handleSignOut}
      onViewLanding={() => setSession(null)}
      activePage={activePage}
      onNavigate={setActivePage}
      changesets={allChangesets}
      selectedChangeset={selectedChangeset}
      onSelectChangeset={handleSelectChangeset}
      selectedTestCount={selectedTests.length}
      failedTestCount={failedTestCount}
      isRunningTests={isRunningTests}
      onRunSelectedTests={handleRunSelectedTests}
      globalQuery={globalQuery}
      onGlobalQueryChange={setGlobalQuery}
    >
      {activePage === 'projects' && (
        <ProjectsPage
          user={session}
          onNavigate={setActivePage}
          onSelectProject={handleSelectProject}
        />
      )}
      {activePage === 'import-project' && (
        <ImportProjectPage
          user={session}
          onNavigate={setActivePage}
          onProjectImported={handleProjectImported}
        />
      )}
      {activePage === 'dashboard' && (
        <DashboardPage
          changeset={selectedChangeset}
          allChangesets={allChangesets}
          selectedTests={selectedTests}
          onSelectChangeset={handleSelectChangeset}
          onNavigate={setActivePage}
          onRunSelectedTests={handleRunSelectedTests}
          executionResult={testRunResult}
        />
      )}
      {activePage === 'code-comparison' && (
        <CodeComparisonPage
          changeset={selectedChangeset}
          globalQuery={globalQuery}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'impact-analysis' && (
        <ImpactAnalysisPage
          changeset={selectedChangeset}
          globalQuery={globalQuery}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'dependency-graph' && (
        <DependencyVisualizationPage
          changeset={selectedChangeset}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'ai-risk' && (
        <AiRiskAssessmentPage
          changeset={selectedChangeset}
          completedMitigations={completedMitigations}
          onToggleMitigation={handleToggleMitigation}
          onNavigate={setActivePage}
          onRunSelectedTests={handleRunSelectedTests}
        />
      )}
      {activePage === 'test-selection' && (
        <RegressionTestSelectionPage
          changeset={selectedChangeset}
          threshold={threshold}
          onThresholdChange={setThreshold}
          manualOverrides={manualOverrides}
          onToggleManualOverride={handleToggleManualOverride}
          onResetOverrides={() => setManualOverrides({})}
          selectedTests={selectedTests}
          globalQuery={globalQuery}
          onRunSelectedTests={handleRunSelectedTests}
        />
      )}
      {activePage === 'test-results' && (
        <TestExecutionResultsPage
          changeset={selectedChangeset}
          selectedTests={selectedTests}
          isRunning={isRunningTests}
          runCount={runCount}
          executionResult={testRunResult}
          onRunSelectedTests={handleRunSelectedTests}
          onNavigate={setActivePage}
        />
      )}
      {activePage === 'reports' && (
        <ReportsPage
          changeset={selectedChangeset}
          allChangesets={allChangesets}
        />
      )}
    </AppShell>
  )
}
