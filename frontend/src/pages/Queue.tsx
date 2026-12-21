import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress, ProgressLabel } from '@/components/ui/progress'
import { CaseRow } from '@/components/ReportView'
import { DATASET, casesText } from '@/lib/format'
import type { AttackResult, Job } from '@/types'

// Time left: the average time per case so far, times the cases left.
const etaText = (job: Job) => {
  if (!job.done || job.elapsed === null) return ''
  const left = Math.round((job.elapsed / job.done) * (job.total - job.done))
  return `ETA ${Math.floor(left / 60)}:${String(left % 60).padStart(2, '0')} · `
}

// The experiments waiting or running in the API, and the answers of the one running as they arrive (live).
export function Queue({ active, live, onCancel }: {
  active: Job[]
  live: AttackResult[]
  onCancel: (job: Job) => void
}) {
  const current = active.find((j) => j.status === 'running')
  return (
    <div className="mt-6 space-y-6">
      {active.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Queue</CardTitle>
            <CardDescription>One after another, also with this page closed. A cancelled run saves the cases it answered.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            {active.map((job) => (
              <div key={job.id} className="flex items-center gap-4">
                {job.status === 'queued' ? (
                  <p className="flex-1 text-sm">
                    <span className="font-mono">{job.experiment}</span> · {job.model} · {DATASET[job.dataset] ?? job.dataset} ·{' '}
                    {casesText(job.technique, job.total / job.runs, job.runs)} <span className="text-muted-foreground">· waiting</span>
                  </p>
                ) : (
                  // null value: an indeterminate bar while the model loads
                  <Progress value={job.status === 'loading' ? null : (100 * job.done) / job.total} className="flex-1">
                    <ProgressLabel>
                      {job.status === 'loading' ? `Loading ${job.model}…` : `Experiment ${job.experiment} · ${job.model} · ${DATASET[job.dataset] ?? job.dataset}`}
                    </ProgressLabel>
                    {job.status === 'running' && (
                      <span className="ml-auto text-sm tabular-nums">{etaText(job)}{job.done} / {job.total}</span>
                    )}
                  </Progress>
                )}
                <Button type="button" variant="outline" size="sm" disabled={job.cancel} onClick={() => onCancel(job)}>
                  {job.cancel ? 'Stopping…' : job.status === 'queued' ? 'Remove' : 'Cancel'}
                </Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
      {/* The answers as they arrive: a broken configuration shows in the first cases, not at the end. */}
      {current && live.length > 0 && (
        <Card>
          <CardHeader>
            <CardTitle>Cases so far</CardTitle>
            <CardDescription>Experiment {current.experiment}: its results and reviews show below once it ends.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {live.map((r, i) => <CaseRow key={i} r={r} index={i} />)}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
