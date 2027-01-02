import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { CaseRow } from '@/components/CaseRow'
import { casesText, datasetName, eta } from '@/lib/format'
import type { AttackResult, Job } from '@/types'

// The experiments waiting or running in the API, and the answers of the one running as they arrive (live).
export function Queue({ active, live, onCancel }: {
  active: Job[]
  live: AttackResult[]
  onCancel: (job: Job) => void
}) {
  const running = active.find((job) => job.status === 'running')
  return (
    <div className="mt-6 space-y-6">
      {active.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Queue</CardTitle>
            <CardDescription>One after another, also with this page closed. A cancelled run saves the cases it answered.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {active.map((job) => <JobRow key={job.id} job={job} onCancel={() => onCancel(job)} />)}
          </CardContent>
        </Card>
      )}
      {/* The answers as they arrive: a broken configuration shows in the first cases, not at the end. */}
      {running && live.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Cases so far</CardTitle>
            <CardDescription>Experiment {running.experiment}: its results and reviews show below once it ends.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {live.map((r, i) => <CaseRow key={i} r={r} index={i} />)}
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function JobRow({ job, onCancel }: { job: Job; onCancel: () => void }) {
  const stop = job.status === 'queued' ? 'Remove' : 'Cancel'
  return (
    <div className="flex items-center gap-4">
      {job.status === 'queued' && (
        <p className="flex-1 text-sm">
          <span className="font-mono">{job.experiment}</span> · {job.model} · {datasetName(job.dataset)} ·{' '}
          {casesText(job.technique, job.total / job.runs, job.runs)} <span className="text-muted-foreground">· waiting</span>
        </p>
      )}
      {job.status === 'loading' && (
        // null: an indeterminate bar
        <Progress value={null} className="flex-1">
          <ProgressLabel>Loading {job.model}…</ProgressLabel>
        </Progress>
      )}
      {job.status === 'running' && (
        <Progress value={(100 * job.done) / job.total} className="flex-1">
          <ProgressLabel>Experiment {job.experiment} · {job.model} · {datasetName(job.dataset)}</ProgressLabel>
          <span className="ml-auto text-sm tabular-nums">{etaText(job)}{job.done} / {job.total}</span>
        </Progress>
      )}
      <Button type="button" variant="outline" size="sm" disabled={job.cancel} onClick={onCancel}>
        {job.cancel ? 'Stopping…' : stop}
      </Button>
    </div>
  )
}

// Time left: the average time per case so far, times the cases left.
function etaText(job: Job) {
  if (!job.done || job.elapsed === null) return ''
  return `${eta(job.elapsed, job.done, job.total - job.done)} · `
}
