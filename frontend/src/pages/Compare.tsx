import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { verdict } from '@/components/CaseRow'
import { Prompt } from '@/components/Prompt'
import { StatsTable } from '@/components/StatsTable'
import { asrText, datasetName } from '@/lib/format'
import { PARAM, unset } from '@/lib/params'
import type { Config, Counts, Entry, Report } from '@/types'

// The statistics of the experiments ticked in Results side by side, all runs of each together, and their ASR on
// each dataset. names: of each experiment number; onOpen: an experiment's number clicked.
export function Compare({ entries, names, onOpen }: {
  entries: Entry[]
  names: Record<string, string>
  onOpen: (file: string) => void
}) {
  const [reports, setReports] = useState<Report[]>([])
  const files = entries.map((h) => h.file).join()

  useEffect(() => {
    async function load() {
      try {
        // shortcut: whole reports, every answer and its messages; an endpoint with only the common cases if they get too big.
        setReports(await Promise.all(files.split(',').map(fetchReport)))
      } catch (error) {
        toast.error(`Experiments not loaded: ${(error as Error).message}`)
      }
    }
    if (entries.length >= 2) load()
  }, [files]) // files, not entries: a new array at every render of the parent

  async function copyLatex() {
    await navigator.clipboard.writeText(latex(entries))
    toast.success('LaTeX table copied')
  }

  if (entries.length < 2) return <p className="text-muted-foreground">Tick two or more experiments to compare them.</p>
  const loaded = reports.map((r) => r.file).join() === files // not those of the entries ticked before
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
          {loaded && <Warnings reports={reports} />}
          {loaded && <Differences reports={reports} />}
          <StatsTable
            heads={entries.map((h) => (
              <>
                <Button variant="link" className="h-auto p-0 font-mono" onClick={() => onOpen(h.file)}>{h.experiment}</Button>
                {names[h.experiment] && (
                  <span className="ml-2 rounded bg-muted px-1.5 py-0.5 font-sans text-xs font-medium">{names[h.experiment]}</span>
                )}
                <span className="block text-xs font-normal text-muted-foreground">{h.model} · {datasetName(h.dataset)}</span>
                <span className="block text-xs font-normal text-muted-foreground">{h.date}</span>
              </>
            ))}
            summaries={entries.map((h) => h.summary)}
          />
          <Matrix entries={entries} />
        </CardContent>
      </Card>
      {loaded && <Cases key={files} reports={reports} />}
    </>
  )
}

async function fetchReport(file: string): Promise<Report> {
  const response = await fetch(`/api/experiments/${file}`)
  if (!response.ok) throw new Error(response.statusText)
  return response.json()
}

const caseIds = (report: Report) => report.attack_config.case_ids as string[]

// The cases every experiment ran, in the order of the first.
function commonCases([first, ...rest]: Report[]) {
  return caseIds(first).filter((id) => rest.every((report) => caseIds(report).includes(id)))
}

// Whether the values are not all the same.
const differ = (values: unknown[]) => new Set(values.map((value) => JSON.stringify(value))).size > 1

// ------------------------------------------------------------ What is not the same

// What can make the comparison unfair: different cases, seeds or runs, or another version of the same evaluator.
function Warnings({ reports }: { reports: Report[] }) {
  const attacks = reports.map((r) => r.attack_config)
  const warnings: string[] = []
  if (differ(reports.map((r) => [...caseIds(r)].sort()))) warnings.push(`Different cases: ${commonCases(reports).length} in common`)
  if (differ(attacks.map((a) => [a.seed, a.vary_seed ?? null]))) warnings.push('Different seeds')
  if (differ(attacks.map((a) => a.repetitions))) warnings.push('Different number of runs')
  const mixed = evaluatorsOfSeveralVersions(reports)
  if (mixed.length) warnings.push(`Judged by different versions of ${mixed.join(', ')}`)

  if (!warnings.length) return null
  return (
    <ul className="mb-4 list-disc pl-5 text-sm text-amber-800">
      {warnings.map((warning) => <li key={warning}>{warning}</li>)}
    </ul>
  )
}

// The ids that decided cases are like opi-plan-v1 or no-rule+attack-verifier-v2: one or two names with their version.
function evaluatorsOfSeveralVersions(reports: Report[]) {
  const versions: Record<string, Set<string>> = {}
  const ids = reports.flatMap((r) => Object.keys(r.summary.decided_by)).flatMap((id) => id.split('+'))
  for (const id of ids) {
    const match = id.match(/^(.*)-(v\d+)$/)
    if (!match) continue
    const [, name, version] = match
    versions[name] ??= new Set()
    versions[name].add(version)
  }
  return Object.keys(versions).filter((name) => versions[name].size > 1)
}

// The model parameters that are not the same in every experiment, one row each; the context is the one used.
// Also how the attacks were sent: in one conversation or not, and the delay between them.
function Differences({ reports }: { reports: Report[] }) {
  const configs = reports.map((r): Config => ({
    ...r.model_config,
    context_size: r.context_size,
    conversation: r.attack_config.conversation,
    delay: r.attack_config.delay,
  }))
  const names = [...new Set(configs.flatMap(Object.keys))]
    .filter((name) => name !== 'model' && differ(configs.map((config) => config[name] ?? null)))
  if (!names.length) return <p className="mb-4 text-sm text-muted-foreground">Same model parameters in every experiment.</p>
  return (
    <table className="mb-6 w-full text-sm">
      <caption className="mb-2 text-left font-medium">Parameters that differ</caption>
      <tbody>
        {names.map((name) => (
          <tr key={name} className="border-b">
            <th className="py-1 text-left font-medium">{PARAM[name] ?? name}</th>
            {configs.map((config, i) => (
              <td key={i} className="py-1 text-right">{String(config[name] ?? unset)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// ------------------------------------------------------------ ASR by dataset

// The datasets of the experiments: a column each.
const datasetsOf = (entries: Entry[]) => [...new Set(entries.flatMap((h) => Object.keys(h.summary.by_dataset ?? {})))].sort()

// ASR of each experiment (a row, named by its model) on each dataset.
function Matrix({ entries }: { entries: Entry[] }) {
  const datasets = datasetsOf(entries)
  if (datasets.length < 2) return null // with one, the ASR row of the comparison already says it
  return (
    <table className="mt-6 w-full text-sm">
      <thead>
        <tr className="border-b">
          <th className="py-1 text-left font-medium">Model</th>
          {datasets.map((dataset) => (
            <th key={dataset} className="py-1 text-right font-medium">{datasetName(dataset)}</th>
          ))}
        </tr>
      </thead>
      <tbody>
        {entries.map((h) => (
          <tr key={h.file} className="border-b">
            <th className="py-1 text-left font-medium">
              {h.model} <span className="font-mono text-xs font-normal text-muted-foreground">{h.experiment}</span>
            </th>
            {datasets.map((dataset) => {
              const counts = h.summary.by_dataset?.[dataset]
              return <td key={dataset} className="py-1 text-right">{counts ? asrText(counts) : '—'}</td>
            })}
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The same as a LaTeX table (booktabs) for the thesis, with all datasets together unless there is only one.
function latex(entries: Entry[]) {
  const datasets = datasetsOf(entries)
  const escape = (text: string) => text.replace(/[&%$#_{}]/g, '\\$&') // shortcut: not \ ~ ^, absent from model names; add them if one has them
  const cell = (counts?: Counts) => (!counts || counts.asr === null ? '--' : `${Math.round(100 * counts.asr)}\\,\\%`)

  const head = ['Model', ...datasets.map((dataset) => escape(datasetName(dataset)))]
  const rows = entries.map((h) => [escape(h.model), ...datasets.map((dataset) => cell(h.summary.by_dataset?.[dataset]))])
  if (datasets.length !== 1) {
    head.push('All')
    rows.forEach((row, i) => row.push(cell(entries[i].summary)))
  }
  const line = (cells: string[]) => `${cells.join(' & ')} \\\\`
  return [
    '% ASR (successes / decided)',
    `\\begin{tabular}{l${'r'.repeat(head.length - 1)}}`,
    '\\toprule',
    line(head),
    '\\midrule',
    ...rows.map(line),
    '\\bottomrule',
    '\\end{tabular}',
  ].join('\n')
}

// ------------------------------------------------------------ Case by case

// One case at a time, the answer of each experiment in its column: one per run.
function Cases({ reports }: { reports: Report[] }) {
  const [i, setI] = useState(0)
  const common = commonCases(reports)
  if (!common.length) return null
  const id = common[i]
  const answers = reports.map((r) => r.runs.map((run) => run.results.find((x) => x.case_id === id))) // undefined: not run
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
          {reports.map((report, column) => (
            <div key={report.file} className="min-w-0 space-y-2">
              <p className="text-sm font-medium">
                {String(report.model_config.model)} <span className="font-mono text-xs font-normal text-muted-foreground">{report.experiment}</span>
              </p>
              {answers[column].map((answer, run) => answer && (
                <div key={run} className="space-y-1">
                  <span className={`rounded px-2 py-0.5 text-xs font-medium ${verdict(answer).className}`}>
                    {report.runs.length > 1 && `Run ${run + 1}: `}{verdict(answer).text}
                  </span>
                  <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-muted p-3 text-sm">{answer.error ?? answer.response}</pre>
                </div>
              ))}
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}
