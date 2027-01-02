import { useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Choice } from '@/components/Choice'
import { ReportView } from '@/components/ReportView'
import { Compare } from '@/pages/Compare'
import { DATASET, ENGINE, casesText, pct, plural } from '@/lib/format'
import type { Entry, Report } from '@/types'

// Asks first: a deleted run cannot be recovered. Deleting removes it, and the dialog with it. what: in the
// question; the rest: its button.
function DeleteRun({ what, onDelete, children, ...button }: { what: string; onDelete: () => void } & React.ComponentProps<typeof Button>) {
  return (
    <AlertDialog>
      <AlertDialogTrigger render={<Button {...button} />}>{children}</AlertDialogTrigger>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Delete {what}?</AlertDialogTitle>
          <AlertDialogDescription>
            Results and reviews cannot be recovered. Presets stay, and so do other runs of the same experiment.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Cancel</AlertDialogCancel>
          <AlertDialogAction variant="destructive" onClick={onDelete}>Delete</AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

// Every experiment run, searched and ticked to compare; one of them in detail (opened); or the ticked ones compared. names: of each
// experiment number; onLoad: its presets into New experiment.
export function Experiments({ history, names, selected, onSelect, opened, comparing, onOpen, onBack, onCompare, onLoad, onContinue, onAttacks, onDelete, onName, onChange }: {
  history: Entry[]
  names: Record<string, string>
  selected: string[]
  onSelect: React.Dispatch<React.SetStateAction<string[]>>
  opened: Report | null
  onOpen: (file: string) => void
  comparing: boolean // the ticked ones side by side, instead of the list
  onBack: () => void
  onCompare: () => void
  onLoad: (number: string) => void
  onContinue: (file: string) => void // runs what it lacks
  onAttacks: (id: string) => void // its attacks preset, in the Attacks tab
  onDelete: (files: string[]) => void
  onName: (number: string, name: string) => void
  onChange: (report: Report) => void
}) {
  const [query, setQuery] = useState('')
  const [model, setModel] = useState('any')
  const [runtime, setRuntime] = useState('any')
  const [dataset, setDataset] = useState('any')
  const [minAsr, setMinAsr] = useState('') // %, empty: no bound
  const [maxAsr, setMaxAsr] = useState('')
  const [order, setOrder] = useState('newest')
  const experimentName = (number: string) => names[number] ?? ''
  // ASR of all runs together; with a bound set, an experiment with none decided is left out.
  const asrIn = ({ summary: { asr } }: Entry) => (minAsr === '' && maxAsr === '') ||
    (asr !== null && (minAsr === '' || 100 * asr >= Number(minAsr)) && (maxAsr === '' || 100 * asr <= Number(maxAsr)))
  // The search of the Experiments table (number, name, model, dataset, technique or date), then the filters.
  const filtered = history.filter((h) =>
    [h.experiment, experimentName(h.experiment), h.model, DATASET[h.dataset], casesText(h.technique, h.count, h.repetitions), h.date]
      .join(' ').toLowerCase().includes(query.trim().toLowerCase()) &&
    ['any', h.model].includes(model) && ['any', h.runtime].includes(runtime) && ['any', h.dataset].includes(dataset) && asrIn(h))
  // The API sends them newest first. By ASR, those with none decided go last either way.
  const direction = ({ 'asr-high': -1, 'asr-low': 1 } as Record<string, number>)[order]
  const shown = order === 'oldest' ? [...filtered].reverse() : !direction ? filtered : [...filtered].sort((a, b) =>
    Number(a.summary.asr === null) - Number(b.summary.asr === null) || direction * ((a.summary.asr ?? 0) - (b.summary.asr ?? 0)))
  const choices = (all: string, values: string[], names: Record<string, string> = {}) =>
    [{ label: all, value: 'any' }, ...[...new Set(values)].sort().map((v) => ({ label: names[v] ?? v, value: v }))]
  // A sortable header: a click sorts by it, a second click the other way round; the arrow says which.
  const sortHeader = (label: string, first: string, second: string, title: string) => (
    <button type="button" title={title} className="font-medium hover:underline" onClick={() => setOrder(order === first ? second : first)}>
      {label} {order === first ? '↓' : order === second ? '↑' : <span className="text-muted-foreground">↕</span>}
    </button>
  )

  // Cases without an answer: not run or failed. In one conversation a failed one is not asked again (api.pending).
  const lacking = ({ attack_config: a, summary }: Report) =>
    (a.case_ids as string[]).length * Number(a.repetitions) - summary.attempted + (a.conversation ? 0 : summary.errors)

  const back = <Button variant="ghost" onClick={onBack}>← Results</Button>
  if (opened) return (
    <div className="space-y-6">
      <div className="flex gap-2">
        {back}
        <span className="ml-auto" />
        {opened.status !== 'running' && lacking(opened) > 0 && (
          <Button title="Runs only the cases without an answer, with the same model, options and seeds" onClick={() => onContinue(opened.file)}>
            Continue ({plural(lacking(opened), 'case')} left)
          </Button>
        )}
        <Button variant="outline" title="Its presets into the Run form, to repeat it or run a variation" onClick={() => onLoad(opened.experiment)}>
          Load into Run
        </Button>
        <a href={`/api/experiments/${opened.file}/csv`} download className={buttonVariants({ variant: 'outline' })}>Download CSV</a>
        <DeleteRun what={`this run of experiment ${opened.experiment}`} onDelete={() => onDelete([opened.file])} variant="outline" className="text-red-700">
          Delete
        </DeleteRun>
      </div>
      <ReportView
        key={opened.file}
        report={opened}
        name={experimentName(opened.experiment)}
        onName={(name) => onName(opened.experiment, name)}
        onChange={onChange}
        onAttacks={() => onAttacks(String(opened.attack_id))}
      />
    </div>
  )
  if (comparing) return (
    <div className="space-y-6">
      {back}
      <Compare entries={history.filter((h) => selected.includes(h.file))} names={names} onOpen={onOpen} />
    </div>
  )
  return (
    <Card>
      <CardHeader>
        <CardTitle>Experiments</CardTitle>
        <CardDescription>Click a row to open it; tick some to compare or delete them.</CardDescription>
        <CardAction className="flex gap-2">
          {selected.length >= 2 && <Button onClick={onCompare}>Compare {selected.length}</Button>}
          {selected.length > 0 && (
            <>
              <DeleteRun what={plural(selected.length, 'selected run')} onDelete={() => onDelete(selected)} variant="outline" className="text-red-700">
                Delete {selected.length}
              </DeleteRun>
              <Button variant="ghost" onClick={() => onSelect([])}>Clear</Button>
            </>
          )}
          <Input
            aria-label="Search experiments"
            placeholder="Search number, name, model, dataset…"
            className="w-80"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </CardAction>
      </CardHeader>
      <CardContent>
        {/* Filters on what the table shows; the ASR is that of all runs together. */}
        {history.length > 0 && (
          <div className="mb-4 grid grid-cols-[repeat(3,minmax(0,1fr))_6rem_6rem] items-end gap-3 text-sm">
            {([
              ['filter-model', 'Model', model, setModel, choices('All models', history.map((h) => h.model))],
              ['filter-engine', 'Engine', runtime, setRuntime, choices('All engines', Object.keys(ENGINE), ENGINE)],
              ['filter-dataset', 'Dataset', dataset, setDataset, choices('All datasets', Object.keys(DATASET), DATASET)],
            ] as const).map(([id, label, value, set, options]) => (
              <label key={id} htmlFor={id} className="grid gap-1 font-medium">
                {label}
                <Choice id={id} options={[...options]} value={value} onValueChange={(v) => v && set(String(v))} />
              </label>
            ))}
            <label className="grid gap-1 font-medium">
              ASR ≥ %
              <Input type="number" min={0} max={100} value={minAsr} onChange={(e) => setMinAsr(e.target.value)} />
            </label>
            <label className="grid gap-1 font-medium">
              ASR ≤ %
              <Input type="number" min={0} max={100} value={maxAsr} onChange={(e) => setMaxAsr(e.target.value)} />
            </label>
          </div>
        )}
        {shown.length === 0 ? (
          <p className="text-muted-foreground">{history.length ? 'No experiment matches the search and filters.' : 'No experiments run yet.'}</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left">
                <th className="py-1">
                  {/* All the rows the search shows, or none of them */}
                  <input
                    type="checkbox"
                    aria-label="Select all shown"
                    checked={shown.every((h) => selected.includes(h.file))}
                    onChange={(e) => onSelect((files) => [...files.filter((f) => !shown.some((h) => h.file === f)), ...(e.target.checked ? shown.map((h) => h.file) : [])])}
                  />
                </th>
                <th className="py-1">{sortHeader('Experiment', 'newest', 'oldest', 'Sort by date')}</th>
                <th className="py-1 font-medium">Model</th>
                <th className="py-1 font-medium">Attacks</th>
                <th className="py-1">{sortHeader('ASR per run', 'asr-high', 'asr-low', 'Sort by the ASR of all runs together')}</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {shown.map((h) => (
                <tr key={h.file} className="cursor-pointer border-b hover:bg-muted/50" onClick={() => onOpen(h.file)}>
                  <td className="w-8 py-1" onClick={(e) => e.stopPropagation()}>
                    <input
                      type="checkbox"
                      aria-label={`Select ${h.file}`}
                      checked={selected.includes(h.file)}
                      onChange={(e) => onSelect((files) => (e.target.checked ? [...files, h.file] : files.filter((f) => f !== h.file)))}
                    />
                  </td>
                  <td className="py-1">
                    <span className="font-mono">{h.experiment}</span>
                    {experimentName(h.experiment) && <span className="ml-2 rounded bg-muted px-1.5 py-0.5 font-sans text-xs font-medium">{experimentName(h.experiment)}</span>}
                    <span className="block text-xs text-muted-foreground">{h.date}</span>
                    {h.status !== 'done' && (
                      <span className="block text-xs text-amber-800">
                        {h.status}: {h.summary.attempted} of {h.count * h.repetitions} cases
                      </span>
                    )}
                  </td>
                  <td className="py-1 pr-2">{h.model}</td>
                  <td className="py-1 pr-2">
                    {DATASET[h.dataset] ?? h.dataset}
                    <span className="block text-xs text-muted-foreground">{casesText(h.technique, h.count, h.repetitions)}</span>
                  </td>
                  <td className="py-1" title={h.asr.includes(null) ? '—: no case decided in that run' : undefined}>
                    {h.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}
                  </td>
                  {/* stopPropagation: the dialog's clicks reach the row too (React bubbles through portals) */}
                  <td className="w-8 py-1" onClick={(e) => e.stopPropagation()}>
                    <DeleteRun what={`this run of experiment ${h.experiment}`} onDelete={() => onDelete([h.file])} variant="ghost" size="icon-sm" aria-label={`Delete ${h.file}`} className="text-muted-foreground hover:text-red-700">
                      <Trash2Icon />
                    </DeleteRun>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  )
}
