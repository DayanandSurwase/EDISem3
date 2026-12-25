import React, { useMemo, useState } from 'react'
import { Check, Download, FileText } from 'lucide-react'
import type { ChangesetAnalysis, ModuleHotspot, ReportMetric, ReportMetricPoint } from '../../types/analysis'
import { REPORT_METRIC_META, buildReportSeries } from '../../data/chartSeries'
import { PeakChartPanel } from '../charts/PeakChartPanel'
import { Card, PrimaryButton, SectionHeader } from '../ui/Primitives'

interface ReportsPageProps {
  changeset: ChangesetAnalysis
  allChangesets: ChangesetAnalysis[]
}

export function ReportsPage({ changeset, allChangesets }: ReportsPageProps) {
  const [exportFormat, setExportFormat] = useState<'markdown' | 'json' | 'csv'>('markdown')
  const [downloadedRecently, setDownloadedRecently] = useState(false)
  const [metric, setMetric] = useState<ReportMetric>('changes')

  const trendData: ReportMetricPoint[] = useMemo(() => allChangesets.map((item) => ({
    week: `${item.repo} · ${item.commitSha.slice(0, 8)}`,
    changedFiles: item.diffFiles.length,
    candidateTests: item.tests.length,
    riskScore: item.overallRiskScore,
  })), [allChangesets])

  const hotspots: ModuleHotspot[] = useMemo(() => {
    const groups = new Map<string, { files: Set<string>; lines: number; tests: Set<string> }>()
    for (const item of [changeset]) {
      for (const file of item.diffFiles) {
        const module = file.module || '.'
        const group = groups.get(module) ?? { files: new Set<string>(), lines: 0, tests: new Set<string>() }
        group.files.add(`${item.id}:${file.path}`)
        group.lines += file.additions + file.deletions
        item.tests.filter((test) => test.linkedEntities.includes(file.path)).forEach((test) => group.tests.add(test.filePath))
        groups.set(module, group)
      }
    }
    return [...groups.entries()].map(([module, group]) => ({
      module,
      filesChanged: group.files.size,
      linesChanged: group.lines,
      candidateTests: group.tests.size,
    })).sort((a, b) => b.linesChanged - a.linesChanged)
  }, [changeset])

  const metricSeries = useMemo(() => buildReportSeries(trendData, metric), [trendData, metric])
  const buildReportPayload = () => {
    const report = {
      generatedAt: new Date().toISOString(),
      analysis: {
        repository: changeset.repo,
        commit: changeset.commitSha,
        base: changeset.baseBranch,
        target: changeset.branch,
        changedFiles: changeset.diffFiles.length,
        candidateTestFiles: changeset.tests.length,
        riskScore: changeset.overallRiskScore,
        riskModel: changeset.riskModel ?? null,
        dataSource: changeset.dataSource ?? 'unlabeled',
      },
      analyzedRepositories: trendData,
      moduleBreakdown: hotspots,
      limitations: [
        'A repository analysis is a snapshot, not a historical CI time series.',
        'Candidate test files are recommendations; execution results are available only after running selected local tests.',
        'Risk scores are model estimates and are not proof of defects.',
      ],
    }
    if (exportFormat === 'json') return JSON.stringify(report, null, 2)
    if (exportFormat === 'csv') {
      const rows = hotspots.map((item) => `${item.module},${item.filesChanged},${item.linesChanged},${item.candidateTests}`)
      return ['module,files_changed,lines_changed,candidate_tests', ...rows].join('\n')
    }
    return `# CodeSentra Repository Analysis\n\n**Repository:** ${changeset.repo}  \n**Base → target:** ${changeset.baseBranch} → ${changeset.branch}  \n**Commit:** ${changeset.commitSha}  \n**Data source:** ${changeset.dataSource ?? 'not recorded'}\n\n## Summary\n\n${changeset.aiSummary}\n\n- Changed files: ${changeset.diffFiles.length}\n- Candidate test files: ${changeset.tests.length}\n- Model risk estimate: ${changeset.overallRiskScore}/100 (${changeset.riskModel ?? 'model unavailable'})\n\n## Module breakdown\n\n${hotspots.map((item) => `- ${item.module}: ${item.filesChanged} files, ${item.linesChanged} changed lines, ${item.candidateTests} linked test files`).join('\n') || '- No changed-file data available.'}\n\n## Limitations\n\n${report.limitations.map((item) => `- ${item}`).join('\n')}\n`
  }

  const handleDownload = () => {
    const content = buildReportPayload()
    const ext = exportFormat === 'markdown' ? 'md' : exportFormat
    const blob = new Blob([content], { type: 'text/plain;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `codesentra-${changeset.id}-report.${ext}`
    anchor.click()
    URL.revokeObjectURL(url)
    setDownloadedRecently(true)
    window.setTimeout(() => setDownloadedRecently(false), 2500)
  }

  return (
    <div className="space-y-8">
      <SectionHeader
        kicker="Repository-derived metrics"
        title="Analysis"
        highlight="Reports"
        description="Reports summarize saved repository analyses. No historical CI telemetry is inferred when it has not been collected."
        actions={
          <div className="flex items-center gap-2">
            <select aria-label="Export format" value={exportFormat} onChange={(event) => setExportFormat(event.target.value as typeof exportFormat)} className="rounded-[10px] border border-line bg-paper px-3 py-2 text-[12px] text-ink">
              <option value="markdown">Markdown</option><option value="json">JSON</option><option value="csv">CSV</option>
            </select>
            <PrimaryButton size="sm" onClick={handleDownload}>
              {downloadedRecently ? <><Check className="h-4 w-4" /> Exported</> : <><Download className="h-4 w-4" /> Export report</>}
            </PrimaryButton>
          </div>
        }
      />

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        {[
          ['Saved analyses', allChangesets.length],
          ['Changed files in current analysis', changeset.diffFiles.length],
          ['Candidate test files', changeset.tests.length],
        ].map(([label, value]) => (
          <Card key={label} padded="sm" className="space-y-2">
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-muted">{label}</div>
            <div className="text-[28px] font-bold text-ink">{value}</div>
          </Card>
        ))}
      </section>

      <Card className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-[0.08em] text-sage-deep">Observed analysis records</div>
            <h2 className="mt-1 text-[20px] font-semibold text-ink">Repository snapshots</h2>
          </div>
          <div className="flex gap-2">
            {(Object.keys(REPORT_METRIC_META) as ReportMetric[]).map((item) => (
              <button key={item} type="button" onClick={() => setMetric(item)} aria-pressed={metric === item} className={`rounded-[9px] border px-3 py-1.5 text-[12px] ${metric === item ? 'border-sage bg-sage/10 text-ink' : 'border-line bg-paper text-muted'}`}>
                {REPORT_METRIC_META[item].label}
              </button>
            ))}
          </div>
        </div>
        <PeakChartPanel series={metricSeries} defaultPeriod="Analyzed repositories" title={REPORT_METRIC_META[metric].title} updatedText="Saved analyses" tone="sage" maxWidth={500} />
      </Card>

      <Card padded="none" className="overflow-hidden">
        <div className="border-b border-line bg-mist px-5 py-4">
          <div className="flex items-center gap-2 text-[14px] font-semibold text-ink"><FileText className="h-4 w-4 text-sage-deep" />Current repository module breakdown</div>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left">
            <thead><tr className="border-b border-line text-[11px] uppercase tracking-wide text-muted"><th className="px-5 py-3">Module path</th><th className="px-4 py-3">Files</th><th className="px-4 py-3">Changed lines</th><th className="px-4 py-3">Linked test files</th></tr></thead>
            <tbody className="divide-y divide-line">
              {hotspots.map((item) => <tr key={item.module}><td className="px-5 py-3 font-mono text-[12px] text-ink">{item.module}</td><td className="px-4 py-3 text-[13px]">{item.filesChanged}</td><td className="px-4 py-3 text-[13px]">{item.linesChanged}</td><td className="px-4 py-3 text-[13px]">{item.candidateTests}</td></tr>)}
              {!hotspots.length && <tr><td colSpan={4} className="px-5 py-8 text-center text-[13px] text-muted">Analyze a repository to see changed modules here.</td></tr>}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  )
}
