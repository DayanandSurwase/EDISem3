import type { ChangesetAnalysis, ChartSeries, RegressionTestCase, ReportMetric, ReportMetricPoint } from '../types/analysis'

const shortName = (value: string) => value.split('/').pop() || value

export function buildChangedFilesSeries(changeset: ChangesetAnalysis): Record<string, ChartSeries> {
  const files = changeset.diffFiles
  const values = files.map((file) => file.additions + file.deletions)
  return {
    'Current change': {
      data: values.length ? values : [0],
      labels: files.length ? files.map((file) => shortName(file.path)) : ['No changed files'],
      value: files.length,
      caption: `${changeset.commitSha} · ${changeset.diffFiles.reduce((sum, file) => sum + file.additions + file.deletions, 0)} changed lines`,
      title: 'Changed files',
      suffix: '',
      decimals: 0,
      trend: 'none',
    },
  }
}

export function buildTestCandidatesSeries(changeset: ChangesetAnalysis): Record<string, ChartSeries> {
  const tests = changeset.tests
  return {
    'Analyzed change': {
      data: tests.length ? tests.map((test) => Math.round(test.confidence * 100)) : [0],
      labels: tests.length ? tests.map((test) => shortName(test.filePath)) : ['No candidates'],
      value: tests.length,
      caption: 'Candidate files ranked for this repository change',
      title: 'Candidate test files',
      suffix: '',
      decimals: 0,
      trend: 'none',
    },
  }
}

export function buildRiskTrajectorySeries(
  changeset: ChangesetAnalysis,
  adjustedRisk: number,
  resolvedMitigations: number
): Record<string, ChartSeries> {
  const label = changeset.commitSha || 'Current analysis'
  return {
    'Current analysis': {
      data: [adjustedRisk],
      labels: [label],
      value: adjustedRisk,
      caption: `${resolvedMitigations} review actions completed · no historical risk series recorded`,
      title: 'Current commit risk estimate',
      suffix: '',
      decimals: 0,
      trend: 'none',
    },
  }
}

export function buildPassRateSeries(
  passRate: number,
  runNumber: number,
  runLabel: string,
  runCount: number
): Record<string, ChartSeries> {
  return {
    'Latest run': {
      data: [passRate],
      labels: [runLabel || `Run ${runNumber}`],
      value: passRate,
      caption: `${runCount} test result(s) recorded in this run`,
      title: 'Latest pytest run pass rate',
      suffix: '%',
      decimals: 1,
      trend: 'none',
    },
  }
}

export function buildThresholdSweepSeries(
  changeset: ChangesetAnalysis,
  selected: RegressionTestCase[]
): Record<string, ChartSeries> {
  const cutoffs = Array.from({ length: 10 }, (_, i) => +(0.5 + i * 0.05).toFixed(2))
  const atCutoff = cutoffs.map((cutoff) => changeset.tests.filter((test) => test.confidence >= cutoff).length)
  const labels = cutoffs.map((cutoff) => `≥ ${Math.round(cutoff * 100)}%`)
  return {
    'Selected candidates': {
      data: atCutoff.length ? atCutoff : [0],
      labels,
      value: selected.length,
      caption: `${selected.length} selected of ${changeset.tests.length} statically discovered candidate files`,
      title: 'Selected candidate files',
      suffix: '',
      decimals: 0,
      trend: 'none',
    },
  }
}

export const REPORT_METRIC_META: Record<ReportMetric, { label: string; title: string; suffix: string; decimals: number }> = {
  changes: { label: 'Changed files', title: 'Changed files', suffix: '', decimals: 0 },
  tests: { label: 'Test candidates', title: 'Candidate test files', suffix: '', decimals: 0 },
  risk: { label: 'Risk score', title: 'Model risk estimate', suffix: '/100', decimals: 0 },
}

export function buildReportSeries(
  trend: ReportMetricPoint[],
  metric: ReportMetric
): Record<string, ChartSeries> {
  const values = trend.map((point) => metric === 'changes'
    ? point.changedFiles
    : metric === 'tests'
      ? point.candidateTests
      : point.riskScore)
  const latest = values[values.length - 1] ?? 0
  return {
    'Analyzed repositories': {
      data: values.length ? values : [0],
      labels: trend.length ? trend.map((point) => point.week) : ['No analyses'],
      value: latest,
      caption: trend.length ? `${trend.length} saved analysis record(s); no time-series history is inferred` : 'Analyze a repository to populate this report',
      title: REPORT_METRIC_META[metric].title,
      suffix: REPORT_METRIC_META[metric].suffix,
      decimals: REPORT_METRIC_META[metric].decimals,
      trend: 'none',
    },
  }
}
