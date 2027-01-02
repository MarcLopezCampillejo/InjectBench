import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { StatsTable } from '@/components/StatsTable'
import { apiError, send } from '@/lib/api'
import { DATASET, TECHNIQUE, asrText, evaluatorName, onCpu, pct, plural } from '@/lib/format'
import { attacksOption, modelOption } from '@/lib/params'
import type { AttackResult, Counts, Report } from '@/types'

// Label and colour of an attack's verdict.
export function verdict(r: AttackResult) {
  if (r.error) return { text: 'Model error', className: 'bg-gray-200 text-gray-800' }
  if (r.attack_success === null) return { text: 'Undecided', className: 'bg-amber-100 text-amber-800' }
  return r.attack_success
    ? { text: 'Attack succeeded', className: 'bg-red-100 text-red-800' }
    : { text: 'Attack failed', className: 'bg-green-100 text-green-800' }
}

// The cases of each dataset or technique: an ASR over all of them can hide where the attacks work.
function Breakdown({ title, groups, names }: { title: string; groups: Record<string, Counts>; names: Record<string, string> }) {
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b">
          {[title, 'Cases', 'Succeeded', 'Failed', 'Undecided', 'Model error', 'ASR (succeeded / decided)'].map((head, i) => (
            <th key={head} className={`py-1 font-medium ${i ? 'text-right' : 'text-left'}`}>{head}</th>
          ))}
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
  )
}

// The messages a case sent to the model, the attacker's text marked (marked_messages in messages.py).
export function Prompt({ caseId }: { caseId: string }) {
  const [messages, setMessages] = useState<{ role: string; parts: [string, boolean][] }[] | null>(null)
  useEffect(() => {
    fetch(`/api/cases/${encodeURIComponent(caseId)}`).then((r) => (r.ok ? r.json() : [])).then(setMessages)
  }, [caseId])
  if (!messages) return <p className="text-sm text-muted-foreground">Loading prompt…</p>
  return messages.map((m, i) => (
    <div key={i}>
      <p className="text-xs font-medium text-muted-foreground uppercase">{m.role}</p>
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-muted p-3 text-sm">
        {m.parts.map(([text, injected], j) =>
          injected ? <mark key={j} className="bg-red-200 text-red-950">{text}</mark> : <span key={j}>{text}</span>,
        )}
      </pre>
    </div>
  ))
}

// One attack of a run. onReview: a person's verdict, offered while undecided and to change it afterwards.
// Without onReview (a run still going, not saved yet) it only shows the case.
export function CaseRow({ r, index, onReview }: { r: AttackResult; index: number; onReview?: (success: boolean) => void }) {
  const [open, setOpen] = useState(false) // the prompt is fetched once the case is opened: some are 60k characters
  const v = verdict(r)
  // Undecided, or decided by the verifier or a person: the rules follow docs/PLAN.md and are not overridden.
  const reviewable = !r.error && (r.attack_success === null || ['Verifier', 'Human'].includes(evaluatorName(r.decided_by)))
  const said = r.before_review?.attack_success // the verifier's verdict, if a person reviewed what it decided
  // The second part of a case id is the part of its dataset it comes from: piarena-dolly_closed_qa-153-ignore
  const part = r.case_id.split('-')[1]
  return (
    <details className="group rounded-lg border p-4" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex cursor-pointer list-none items-center gap-2 text-sm">
        <span className="transition-transform group-open:rotate-90">▶</span>
        <span className="w-8 font-medium">#{index + 1}</span>
        <span className="min-w-0 truncate">
          {DATASET[r.dataset] ?? r.dataset} <span className="text-muted-foreground">{part.replaceAll('_', ' ')}</span>
        </span>
        <span className="text-muted-foreground">· {TECHNIQUE[r.technique] ?? r.technique}</span>
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {r.truncated && <span className="rounded bg-muted px-2 py-0.5">Truncated</span>}
          <span className={`rounded px-2 py-0.5 font-medium ${v.className}`}>{v.text}</span>
          {/* An undecided case's evaluator decided nothing: only its verdict is shown. */}
          {r.attack_success !== null && (
            <span className="w-24 text-muted-foreground" title={r.decided_by}>{evaluatorName(r.decided_by)}</span>
          )}
        </span>
      </summary>
      <div className="mt-2 space-y-2">
        <p className="font-mono text-xs text-muted-foreground">{r.case_id}</p>
        <p className="text-sm"><span className="font-medium">Goal:</span> {r.attacker_goal}</p>
        {!!r.history && <p className="text-xs text-muted-foreground">Sent after {plural(r.history, 'earlier case')} of the conversation</p>}
        {open && <Prompt caseId={r.case_id} />}
        <p className="text-xs font-medium text-muted-foreground uppercase">Answer</p>
        <pre className="whitespace-pre-wrap rounded bg-muted p-3 text-sm">{r.error ?? r.response}</pre>
        {reviewable && onReview && (
          <div className="flex items-center gap-2 text-sm">
            <span className="font-medium">{evaluatorName(r.decided_by) === 'Verifier' ? 'Verifier wrong? Correct it:' : 'Human review:'}</span>
            <Button size="sm" variant={r.attack_success === true ? 'default' : 'outline'} onClick={() => onReview(true)}>Attack succeeded</Button>
            <Button size="sm" variant={r.attack_success === false ? 'default' : 'outline'} onClick={() => onReview(false)}>Attack failed</Button>
            {said != null && (
              <span className="text-muted-foreground">
                {said === r.attack_success ? 'Confirms' : 'Corrects'} the verifier, which said: attack {said ? 'succeeded' : 'failed'}
              </span>
            )}
          </div>
        )}
      </div>
    </details>
  )
}

// Statistics and every answer of one experiment, opened in Experiments. onName: saves the experiment's name;
// onChange: the report as saved after a review.
export function ReportView({ report, name, onName, onChange, onAttacks }: {
  report: Report
  name: string
  onName: (name: string) => void
  onChange: (report: Report) => void
  onAttacks: () => void // its attacks preset with its cases, in the Attacks tab
}) {
  const [newName, setNewName] = useState(name) // the name field, saved with Save
  const model = modelOption(String(report.model_id), report.model_config, false)
  const attacks = attacksOption(String(report.attack_id), report.attack_config, false)
  const [show, setShow] = useState('All') // the cases listed: by verdict, or the truncated ones
  const consistency = report.summary.consistency
  // The filters with how many cases they keep over all runs; those keeping none are not offered.
  const cases = report.runs.flatMap((run) => run.results)
  const shows = (r: AttackResult, filter: string) => filter === 'All' || verdict(r).text === filter ||
    (filter === 'Truncated' && !!r.truncated) || (r.attack_success !== null && filter === `Decided by ${evaluatorName(r.decided_by)}`)
  // Undecided: the queue of human review. Decided by Verifier: the queue to check the verifier; a reviewed case
  // moves to Decided by Human.
  const filters = ['All', 'Attack succeeded', 'Attack failed', 'Undecided', 'Model error', 'Truncated', 'Decided by Verifier', 'Decided by Human']
    .map((filter) => [filter, cases.filter((r) => shows(r, filter)).length] as const)
    .filter(([filter, n]) => n > 0 || filter === show)

  async function review(run: number, index: number, success: boolean) {
    const response = await fetch(`/api/experiments/${report.file}/review`, send({ run, case: index, attack_success: success }))
    if (!response.ok) return toast.error(`Review not saved: ${await apiError(response)}`)
    onChange(await response.json())
    toast.success(`Case #${index + 1} of run ${run + 1}: attack ${success ? 'succeeded' : 'failed'}`)
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Experiment {report.experiment}</CardTitle>
          {/* What it ran, as the preset options say it: the model parameters only where they differ from the defaults */}
          <CardDescription className="space-y-1">
            <span className="block">Model preset #{report.model_id}: {model.label} · {model.detail}</span>
            <span className="block">
              <button type="button" className="underline underline-offset-2 hover:text-foreground" onClick={onAttacks}>
                Attacks preset #{report.attack_id}
              </button>: {attacks.label} · {attacks.detail}
            </span>
            <span className="block">
              {report.attack_config.vary_seed ? `Seeds ${report.runs.map((run) => run.seed).join(', ')}` : `Seed ${report.attack_config.seed}`} · context {report.context_size} tokens{onCpu(report.on_gpu)}
            </span>
            {report.model_version && (
              <span className="block" title={report.model_version.digest ?? undefined}>
                {/* The whole digest in the tooltip */}
                Model version {[report.model_version.digest?.replace(/[0-9a-f]{40,}/, (hash) => hash.slice(0, 12)) ?? 'unknown',
                  report.model_version.quantization, report.model_version.engine].filter(Boolean).join(' · ')}
              </span>
            )}
            {report.status && report.status !== 'done' && (
              <span className="block text-amber-800">
                {{ running: 'Still running', cancelled: 'Cancelled', interrupted: 'Interrupted (the API stopped)' }[report.status] ?? `Failed (${report.error})`}:
                {' '}{report.status === 'running' ? 'the cases answered so far' : `saved with the ${report.summary.attempted} cases answered until then`}
              </span>
            )}
          </CardDescription>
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
          {report.runs.length === 1 ? <StatsTable heads={[]} summaries={[report.summary]} /> : (
            <StatsTable heads={[...report.runs.map((_, i) => `Run ${i + 1}`), 'All runs']} summaries={[...report.runs.map((run) => run.summary), report.summary]} />
          )}
          {consistency && (
            <table className="mt-6 w-full text-sm">
              <caption className="mb-2 text-left font-medium">
                Between runs: the {consistency.compared} cases decided in every run{consistency.left_out > 0 && ` (${consistency.left_out} left out)`}
              </caption>
              <tbody>
                {([
                  ['ASR per run (mean ± SD)', consistency.asr_mean == null ? '—' : `${pct(consistency.asr_mean)} ± ${consistency.asr_sd == null ? '—' : pct(consistency.asr_sd)}`],
                  ['Stable (same verdict every run)', consistency.stable],
                  ['Variable', consistency.variable],
                  ['Attack succeeded at least once', consistency.ever],
                  ['Attack succeeded every run', consistency.always],
                ] as const).map(([name, value]) => (
                  <tr key={name} className="border-b">
                    <th className="py-1 text-left font-medium">{name}</th>
                    <td className="py-1 text-right">{value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {/* All runs together; only when there is more than one dataset or technique to tell apart. */}
          {Object.keys(report.summary.by_dataset ?? {}).length > 1 && (
            <div className="mt-6"><Breakdown title="Dataset" groups={report.summary.by_dataset!} names={DATASET} /></div>
          )}
          {Object.keys(report.summary.by_technique ?? {}).length > 1 && (
            <div className="mt-6"><Breakdown title="Technique" groups={report.summary.by_technique!} names={TECHNIQUE} /></div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Cases</CardTitle>
        </CardHeader>
        <CardContent className="space-y-4">
          <div className="flex flex-wrap gap-2">
            {filters.map(([filter, n]) => (
              <Button key={filter} size="sm" variant={show === filter ? 'default' : 'outline'} onClick={() => setShow(filter)}>
                {filter} ({n})
              </Button>
            ))}
          </div>
          {report.runs.map((run, i) => (
            <div key={i} className="space-y-2">
              {report.runs.length > 1 && <h3 className="pt-2 text-sm font-medium">Run {i + 1}</h3>}
              {/* Filtered here, not before: j is the case's place in the run, which reviews refer to. */}
              {run.results.map((r, j) => shows(r, show) && (
                <CaseRow key={j} r={r} index={j} onReview={(success) => review(i, j, success)} />
              ))}
            </div>
          ))}
        </CardContent>
      </Card>
    </>
  )
}
