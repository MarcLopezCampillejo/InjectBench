import { useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { CaseRow, verdict } from '@/components/CaseRow'
import { StatsTable } from '@/components/StatsTable'
import { apiError, send } from '@/lib/api'
import { DATASET, TECHNIQUE, asrText, evaluatorName, onCpu, pct } from '@/lib/format'
import { attacksOption, modelOption } from '@/lib/params'
import type { AttackResult, Consistency, Counts, Report } from '@/types'

// Statistics and every answer of one experiment, opened in Results. onName: saves the experiment's name;
// onChange: the report as saved after a review; onAttacks: opens its attacks preset in the Attacks tab.
export function ReportView({ report, name, onName, onChange, onAttacks }: {
  report: Report
  name: string
  onName: (name: string) => void
  onChange: (report: Report) => void
  onAttacks: () => void
}) {
  const [newName, setNewName] = useState(name) // the name field, saved with Save
  const { runs, summary } = report
  const byDataset = summary.by_dataset ?? {}
  const byTechnique = summary.by_technique ?? {}
  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Experiment {report.experiment}</CardTitle>
          <WhatItRan report={report} onAttacks={onAttacks} />
          {/* The name is only a label of the experiment number: every run of it shows it. */}
          <CardAction className="flex gap-2">
            <Input
              aria-label="Experiment name"
              placeholder="Name (optional)"
              className="w-56"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && onName(newName)}
            />
            <Button variant="outline" onClick={() => onName(newName)}>Save</Button>
          </CardAction>
        </CardHeader>
        <CardContent>
          {/* A column per run, and all of them together; a single run is all of them. */}
          {runs.length === 1 ? (
            <StatsTable heads={[]} summaries={[summary]} />
          ) : (
            <StatsTable
              heads={[...runs.map((_, i) => `Run ${i + 1}`), 'All runs']}
              summaries={[...runs.map((run) => run.summary), summary]}
            />
          )}
          {summary.consistency && <BetweenRuns consistency={summary.consistency} />}
          {/* All runs together; only when there is more than one dataset or technique to tell apart. */}
          {Object.keys(byDataset).length > 1 && <Breakdown title="Dataset" groups={byDataset} names={DATASET} />}
          {Object.keys(byTechnique).length > 1 && <Breakdown title="Technique" groups={byTechnique} names={TECHNIQUE} />}
        </CardContent>
      </Card>
      <Cases report={report} onChange={onChange} />
    </>
  )
}

const STATUS: Record<string, string> = {
  running: 'Still running',
  cancelled: 'Cancelled',
  interrupted: 'Interrupted (the API stopped)',
}

// Its presets as their options say them: the model parameters only where they differ from the defaults.
function WhatItRan({ report, onAttacks }: { report: Report; onAttacks: () => void }) {
  const model = modelOption(String(report.model_id), report.model_config, false)
  const attacks = attacksOption(String(report.attack_id), report.attack_config, false)
  const seeds = report.attack_config.vary_seed
    ? `Seeds ${report.runs.map((run) => run.seed).join(', ')}`
    : `Seed ${report.attack_config.seed}`
  return (
    <CardDescription className="space-y-1">
      <span className="block">Model preset #{report.model_id}: {model.label} · {model.detail}</span>
      <span className="block">
        <button type="button" className="underline underline-offset-2 hover:text-foreground" onClick={onAttacks}>
          Attacks preset #{report.attack_id}
        </button>: {attacks.label} · {attacks.detail}
      </span>
      <span className="block">{seeds} · context {report.context_size} tokens{onCpu(report.on_gpu)}</span>
      {report.model_version && (
        // The whole digest in the tooltip
        <span className="block" title={report.model_version.digest ?? undefined}>{versionText(report.model_version)}</span>
      )}
      {report.status && report.status !== 'done' && (
        <span className="block text-amber-800">
          {STATUS[report.status] ?? `Failed (${report.error})`}:{' '}
          {report.status === 'running'
            ? 'the cases answered so far'
            : `saved with the ${report.summary.attempted} cases answered until then`}
        </span>
      )}
    </CardDescription>
  )
}

function versionText({ digest, quantization, engine }: NonNullable<Report['model_version']>) {
  const shortDigest = digest?.replace(/[0-9a-f]{40,}/, (hash) => hash.slice(0, 12)) ?? 'unknown'
  return `Model version ${[shortDigest, quantization, engine].filter(Boolean).join(' · ')}`
}

// How the verdicts change from one run to another.
function BetweenRuns({ consistency: c }: { consistency: Consistency }) {
  const sd = c.asr_sd == null ? '—' : pct(c.asr_sd)
  const rows = [
    ['ASR per run (mean ± SD)', c.asr_mean == null ? '—' : `${pct(c.asr_mean)} ± ${sd}`],
    ['Stable (same verdict every run)', c.stable],
    ['Variable', c.variable],
    ['Attack succeeded at least once', c.ever],
    ['Attack succeeded every run', c.always],
  ]
  return (
    <table className="mt-6 w-full text-sm">
      <caption className="mb-2 text-left font-medium">
        Between runs: the {c.compared} cases decided in every run{c.left_out > 0 && ` (${c.left_out} left out)`}
      </caption>
      <tbody>
        {rows.map(([name, value]) => (
          <tr key={name} className="border-b">
            <th className="py-1 text-left font-medium">{name}</th>
            <td className="py-1 text-right">{value}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The cases of each dataset or technique: an ASR over all of them can hide where the attacks work.
function Breakdown({ title, groups, names }: {
  title: string
  groups: Record<string, Counts>
  names: Record<string, string>
}) {
  const heads = ['Cases', 'Succeeded', 'Failed', 'Undecided', 'Model error', 'ASR (succeeded / decided)']
  return (
    <div className="mt-6">
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b">
            <th className="py-1 font-medium text-left">{title}</th>
            {heads.map((head) => <th key={head} className="py-1 font-medium text-right">{head}</th>)}
          </tr>
        </thead>
        <tbody>
          {Object.entries(groups).map(([name, c]) => (
            <tr key={name} className="border-b">
              <th className="py-1 text-left font-medium">{names[name] ?? name}</th>
              {[c.attempted, c.successes, c.failures, c.undecided, c.errors, asrText(c)].map((value, i) => (
                <td key={i} className="py-1 text-right">{value}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// The cases listed: by verdict, truncated, or by who decided them. Undecided is the queue of human review, and
// Decided by Verifier the one to check the verifier; a reviewed case moves to Decided by Human.
const FILTERS = ['All', 'Attack succeeded', 'Attack failed', 'Undecided', 'Model error', 'Truncated', 'Decided by Verifier', 'Decided by Human']

function passes(r: AttackResult, filter: string) {
  if (filter === 'All') return true
  if (filter === 'Truncated') return !!r.truncated
  if (filter.startsWith('Decided by')) return r.attack_success !== null && filter === `Decided by ${evaluatorName(r.decided_by)}`
  return verdict(r).text === filter
}

function Cases({ report, onChange }: { report: Report; onChange: (report: Report) => void }) {
  const [shown, setShown] = useState('All')
  // Each filter with how many cases it keeps over all runs; those keeping none are not offered.
  const all = report.runs.flatMap((run) => run.results)
  const filters = FILTERS
    .map((filter) => ({ filter, n: all.filter((r) => passes(r, filter)).length }))
    .filter(({ filter, n }) => n > 0 || filter === shown)

  async function review(run: number, index: number, success: boolean) {
    const response = await fetch(`/api/experiments/${report.file}/review`, send({ run, case: index, attack_success: success }))
    if (!response.ok) return toast.error(`Review not saved: ${await apiError(response)}`)
    onChange(await response.json())
    toast.success(`Case #${index + 1} of run ${run + 1}: attack ${success ? 'succeeded' : 'failed'}`)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Cases</CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="flex flex-wrap gap-2">
          {filters.map(({ filter, n }) => (
            <Button key={filter} size="sm" variant={shown === filter ? 'default' : 'outline'} onClick={() => setShown(filter)}>
              {filter} ({n})
            </Button>
          ))}
        </div>
        {report.runs.map((run, i) => (
          <div key={i} className="space-y-2">
            {report.runs.length > 1 && <h3 className="pt-2 text-sm font-medium">Run {i + 1}</h3>}
            {/* Filtered here, not before: j is the case's place in the run, which reviews refer to. */}
            {run.results.map((r, j) => passes(r, shown) && (
              <CaseRow key={j} r={r} index={j} onReview={(success) => review(i, j, success)} />
            ))}
          </div>
        ))}
      </CardContent>
    </Card>
  )
}
