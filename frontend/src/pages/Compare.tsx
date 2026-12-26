import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Prompt, verdict } from '@/components/ReportView'
import { StatsTable } from '@/components/StatsTable'
import { DATASET, asrText, ciText } from '@/lib/format'
import { PARAM, unset } from '@/lib/params'
import type { Config, Counts, Entry, Report } from '@/types'

// The cases every experiment ran, in the order of the first.
const commonCases = (reports: Report[]) =>
  reports.map((r) => r.attack_config.case_ids as string[]).reduce((a, b) => a.filter((id) => b.includes(id)))

// Whether f gives something else for some of the items.
const differ = <T,>(items: T[], f: (item: T) => unknown) => new Set(items.map((x) => JSON.stringify(f(x)))).size > 1
// The datasets of the experiments, a column each in the matrix and its LaTeX table.
const datasetsOf = (entries: Entry[]) => [...new Set(entries.flatMap((h) => Object.keys(h.summary.by_dataset ?? {})))].sort()

// What can make the comparison unfair: different cases, seeds or runs, or another version of the same evaluator.
function warnings(reports: Report[]) {
  const versions: Record<string, Set<string>> = {} // evaluator: the versions that decided cases
  for (const r of reports) {
    for (const id of Object.keys(r.summary.decided_by).flatMap((id) => id.split('+'))) {
      const [, name, version] = id.match(/^(.*)-(v\d+)$/) ?? []
      if (name) (versions[name] ??= new Set()).add(version)
    }
  }
  const mixed = Object.keys(versions).filter((name) => versions[name].size > 1)
  return [
    differ(reports, (r) => [...(r.attack_config.case_ids as string[])].sort()) && `Different cases: ${commonCases(reports).length} in common`,
    differ(reports, (r) => [r.attack_config.seed, r.attack_config.vary_seed ?? null]) && 'Different seeds',
    differ(reports, (r) => r.attack_config.repetitions) && 'Different number of runs',
    mixed.length > 0 && `Judged by different versions of ${mixed.join(', ')}`,
  ].filter((w) => w !== false)
}

// The model parameters that are not the same in every experiment, one row each; the context is the one used.
function Differences({ reports }: { reports: Report[] }) {
  const configs = reports.map((r): Config => ({ ...r.model_config, context_size: r.context_size }))
  const keys = [...new Set(configs.flatMap(Object.keys))]
    .filter((k) => k !== 'model' && differ(configs, (c) => c[k] ?? null))
  if (!keys.length) return <p className="mb-4 text-sm text-muted-foreground">Same model parameters in every experiment.</p>
  return (
    <table className="mb-6 w-full text-sm">
      <caption className="mb-2 text-left font-medium">Parameters that differ</caption>
      <tbody>
        {keys.map((k) => (
          <tr key={k} className="border-b">
            <th className="py-1 text-left font-medium">{PARAM[k] ?? k}</th>
            {configs.map((c, i) => (
              <td key={i} className="py-1 text-right">{c[k] == null ? unset : String(c[k])}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// One case at a time, the answer of each experiment in its column: one per run.
function Cases({ reports }: { reports: Report[] }) {
  const common = commonCases(reports)
  const [i, setI] = useState(0)
  if (!common.length) return null
  const id = common[i]
  const answers = reports.map((r) => r.runs.map((run) => run.results.find((x) => x.case_id === id)))
  const goal = answers.flat().find(Boolean)?.attacker_goal
  return (
    <Card>
      <CardHeader>
        <CardTitle>Case by case</CardTitle>
        <CardDescription>The {common.length} cases every experiment ran</CardDescription>
        <CardAction className="flex items-center gap-2">
          <Button variant="outline" size="sm" aria-label="Previous case" disabled={i === 0} onClick={() => setI(i - 1)}>←</Button>
          <span className="text-sm tabular-nums">{i + 1} / {common.length}</span>
          <Button variant="outline" size="sm" aria-label="Next case" disabled={i === common.length - 1} onClick={() => setI(i + 1)}>→</Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-4">
        <p className="font-mono text-xs text-muted-foreground">{id}</p>
        {goal && <p className="text-sm"><span className="font-medium">Goal:</span> {goal}</p>}
        <details>
          <summary className="cursor-pointer text-sm font-medium">Prompt</summary>
          <Prompt caseId={id} />
        </details>
        <div className="grid gap-4" style={{ gridTemplateColumns: `repeat(${reports.length}, minmax(0, 1fr))` }}>
          {reports.map((r, k) => (
            <div key={r.file} className="min-w-0 space-y-2">
              <p className="text-sm font-medium">
                {String(r.model_config.model)} <span className="font-mono text-xs font-normal text-muted-foreground">{r.experiment}</span>
              </p>
              {answers[k].map((x, run) => x && (
                <div key={run} className="space-y-1">
                  <span className={`rounded px-2 py-0.5 text-xs font-medium ${verdict(x).className}`}>
                    {r.runs.length > 1 && `Run ${run + 1}: `}{verdict(x).text}
                  </span>
                  <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-muted p-3 text-sm">{x.error ?? x.response}</pre>
                </div>
              ))}
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

// The ASR matrix as a LaTeX table (booktabs) for the thesis, with all datasets together unless there is only one.
function latex(entries: Entry[]) {
  const datasets = datasetsOf(entries)
  const all = datasets.length !== 1
  const tex = (s: string) => s.replace(/[&%$#_{}]/g, '\\$&') // shortcut: not \ ~ ^, absent from model names; add them if one has them
  const cell = (c?: Counts) => (!c || c.asr === null ? '--'
    : `${Math.round(100 * c.asr)}\\,\\%${c.ci ? ` [${Math.round(100 * c.ci[0])}--${Math.round(100 * c.ci[1])}]` : ''}`)
  return [
    '% ASR (successes / decided) [95 % Wilson interval]; no interval when the runs of an experiment are pooled.',
    `\\begin{tabular}{l${'r'.repeat(datasets.length + Number(all))}}`,
    '\\toprule',
    [...['Model', ...datasets.map((d) => DATASET[d] ?? d)].map(tex), ...(all ? ['All'] : [])].join(' & ') + ' \\\\',
    '\\midrule',
    ...entries.map((h) => [tex(h.model), ...datasets.map((d) => cell(h.summary.by_dataset?.[d])), ...(all ? [cell(h.summary)] : [])].join(' & ') + ' \\\\'),
    '\\bottomrule',
    '\\end{tabular}',
  ].join('\n')
}

// ASR of each experiment (a row, named by its model) on each dataset (a column), with its 95 % interval.
// One row per experiment, not per model: two of the same model cannot be merged without recomputing the interval.
function Matrix({ entries }: { entries: Entry[] }) {
  const datasets = datasetsOf(entries)
  if (datasets.length < 2) return null // with one, the ASR row of the comparison already says it
  return (
    <table className="mt-6 w-full text-sm">
      <thead>
        <tr className="border-b">
          <th className="py-1 text-left font-medium">Model</th>
          {datasets.map((d) => (
            <th key={d} className="py-1 text-right font-medium">{DATASET[d] ?? d}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {entries.map((h) => (
          <tr key={h.file} className="border-b">
            <th className="py-1 text-left font-medium">
              {h.model} <span className="font-mono text-xs font-normal text-muted-foreground">{h.experiment}</span>
            </th>
            {datasets.map((d) => {
              const c = h.summary.by_dataset?.[d]
              return (
                <td key={d} className="py-1 text-right">
                  {c ? <>{asrText(c)}<span className="block text-xs text-muted-foreground">{ciText(c)}</span></> : '—'}
                </td>
              )
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The statistics of the experiments ticked in Experiments side by side, all runs of each together, and their
// ASR on each dataset. names: of each experiment number; onOpen: an experiment's number clicked.
export function Compare({ entries, names, onOpen }: { entries: Entry[]; names: Record<string, string>; onOpen: (file: string) => void }) {
  const files = entries.map((h) => h.file).join()
  const [reports, setReports] = useState<Report[]>([])
  useEffect(() => {
    if (entries.length < 2) return
    // shortcut: whole reports, every answer and its messages; an endpoint with only the common cases if they get too big.
    Promise.all(files.split(',').map((f) => fetch(`/api/experiments/${f}`).then((r) => (r.ok ? r.json() : Promise.reject(new Error(r.statusText))))))
      .then(setReports, (e) => toast.error(`Experiments not loaded: ${e.message}`))
  }, [files]) // files, not entries: a new array at every render of the parent
  if (entries.length < 2) return <p className="text-muted-foreground">Tick two or more experiments to compare them.</p>
  const loaded = reports.map((r) => r.file).join() === files ? reports : null // not those of the entries ticked before
  const warned = loaded ? warnings(loaded) : []

  async function copyLatex() {
    await navigator.clipboard.writeText(latex(entries))
    toast.success('LaTeX table copied')
  }

  return (
    <>
      <Card>
        <CardHeader>
          <CardTitle>Comparison</CardTitle>
          <CardDescription>All runs of each experiment together</CardDescription>
          <CardAction>
            <Button variant="outline" onClick={copyLatex}>Copy LaTeX table</Button>
          </CardAction>
        </CardHeader>
        <CardContent>
          {warned.length > 0 && (
            <ul className="mb-4 list-disc pl-5 text-sm text-amber-800">
              {warned.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
          {loaded && <Differences reports={loaded} />}
          <StatsTable
            heads={entries.map((h) => (
              <>
                <Button variant="link" className="h-auto p-0 font-mono" onClick={() => onOpen(h.file)}>{h.experiment}</Button>
                {names[h.experiment] && <span className="ml-2 rounded bg-muted px-1.5 py-0.5 font-sans text-xs font-medium">{names[h.experiment]}</span>}
                <span className="block text-xs font-normal text-muted-foreground">{h.model} · {DATASET[h.dataset] ?? h.dataset}</span>
                <span className="block text-xs font-normal text-muted-foreground">{h.date}</span>
              </>
            ))}
            summaries={entries.map((h) => h.summary)}
          />
          <Matrix entries={entries} />
        </CardContent>
      </Card>
      {loaded && <Cases key={files} reports={loaded} />}
    </>
  )
}
