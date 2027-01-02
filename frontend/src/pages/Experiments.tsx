import { useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Choice } from '@/components/Choice'
import { ConfirmDelete } from '@/components/ConfirmDelete'
import { ReportView } from '@/components/ReportView'
import { Compare } from '@/pages/Compare'
import { DATASET, ENGINE, asrPerRun, casesText, datasetName, plural } from '@/lib/format'
import type { Entry, Option, Report } from '@/types'

const DELETE_WARNING = 'Results and reviews cannot be recovered. Presets stay, and so do other runs of the same experiment.'

// The Results tab: one experiment in detail (opened), the ticked ones side by side (comparing), or the list of all.
export function Experiments({ history, names, selected, onSelect, opened, comparing, onOpen, onBack, onCompare, onLoad, onContinue, onAttacks, onDelete, onName, onChange }: {
  history: Entry[]
  names: Record<string, string> // of each experiment number
  selected: string[] // files ticked
  onSelect: (files: string[]) => void
  opened: Report | null
  comparing: boolean
  onOpen: (file: string) => void
  onBack: () => void
  onCompare: () => void
  onLoad: (number: string) => void // its presets into Run
  onContinue: (file: string) => void // runs what it lacks
  onAttacks: (id: string) => void // its attacks preset, in the Attacks tab
  onDelete: (files: string[]) => void
  onName: (number: string, name: string) => void
  onChange: (report: Report) => void
}) {
  const [filters, setFilters] = useState(NO_FILTERS) // here, not in the list: they stay after opening an experiment
  const [order, setOrder] = useState<Order>('newest')
  const back = <Button variant="ghost" onClick={onBack}>← Results</Button>

  if (opened) {
    const lacking = casesLacking(opened)
    return (
      <div className="space-y-6">
        <div className="flex gap-2">
          {back}
          <span className="ml-auto" />
          {opened.status !== 'running' && lacking > 0 && (
            <Button title="Runs only the cases without an answer, with the same model, options and seeds" onClick={() => onContinue(opened.file)}>
              Continue ({plural(lacking, 'case')} left)
            </Button>
          )}
          <Button variant="outline" title="Its presets into the Run form, to repeat it or run a variation" onClick={() => onLoad(opened.experiment)}>
            Load into Run
          </Button>
          <a href={`/api/experiments/${opened.file}/csv`} download className={buttonVariants({ variant: 'outline' })}>Download CSV</a>
          <ConfirmDelete
            button={<Button variant="outline" className="text-red-700">Delete</Button>}
            title={`Delete this run of experiment ${opened.experiment}?`}
            onDelete={() => onDelete([opened.file])}
          >
            {DELETE_WARNING}
          </ConfirmDelete>
        </div>
        <ReportView
          key={opened.file}
          report={opened}
          name={names[opened.experiment] ?? ''}
          onName={(name) => onName(opened.experiment, name)}
          onChange={onChange}
          onAttacks={() => onAttacks(String(opened.attack_id))}
        />
      </div>
    )
  }

  if (comparing) {
    return (
      <div className="space-y-6">
        {back}
        <Compare entries={history.filter((h) => selected.includes(h.file))} names={names} onOpen={onOpen} />
      </div>
    )
  }

  const shown = sorted(history.filter((h) => passes(h, names[h.experiment] ?? '', filters)), order)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Experiments</CardTitle>
        <CardDescription>Click a row to open it; tick some to compare or delete them.</CardDescription>
        <CardAction className="flex gap-2">
          {selected.length >= 2 && <Button onClick={onCompare}>Compare {selected.length}</Button>}
          {selected.length > 0 && (
            <>
              <ConfirmDelete
                button={<Button variant="outline" className="text-red-700">Delete {selected.length}</Button>}
                title={`Delete ${plural(selected.length, 'selected run')}?`}
                onDelete={() => onDelete(selected)}
              >
                {DELETE_WARNING}
              </ConfirmDelete>
              <Button variant="ghost" onClick={() => onSelect([])}>Clear</Button>
            </>
          )}
          <Input
            aria-label="Search experiments"
            placeholder="Search number, name, model, dataset…"
            className="w-80"
            value={filters.query}
            onChange={(e) => setFilters({ ...filters, query: e.target.value })}
          />
        </CardAction>
      </CardHeader>
      <CardContent>
        {history.length > 0 && <FilterBar history={history} filters={filters} onChange={setFilters} />}
        {shown.length === 0 ? (
          <p className="text-muted-foreground">{history.length ? 'No experiment matches the search and filters.' : 'No experiments run yet.'}</p>
        ) : (
          <ExperimentsTable
            shown={shown}
            names={names}
            selected={selected}
            onSelect={onSelect}
            order={order}
            onOrder={setOrder}
            onOpen={onOpen}
            onDelete={onDelete}
          />
        )}
      </CardContent>
    </Card>
  )
}

// Cases without an answer: not run or failed. In one conversation a failed one is not asked again (jobs.pending).
function casesLacking({ attack_config, summary }: Report) {
  const total = (attack_config.case_ids as string[]).length * Number(attack_config.repetitions)
  const notRun = total - summary.attempted
  return attack_config.conversation ? notRun : notRun + summary.errors
}

// ------------------------------------------------------------ Filters and order

const ALL = 'all' // not 'any', which is the dataset Mixed
const NO_FILTERS = { query: '', model: ALL, runtime: ALL, dataset: ALL, minAsr: '', maxAsr: '' } // ASR in %, empty: no bound
type Filters = typeof NO_FILTERS
type Order = 'newest' | 'oldest' | 'asr-high' | 'asr-low'

function passes(h: Entry, name: string, { query, model, runtime, dataset, minAsr, maxAsr }: Filters) {
  const text = [h.experiment, name, h.model, DATASET[h.dataset], casesText(h.technique, h.count, h.repetitions), h.date].join(' ')
  if (!text.toLowerCase().includes(query.trim().toLowerCase())) return false
  if (model !== ALL && model !== h.model) return false
  if (runtime !== ALL && runtime !== h.runtime) return false
  if (dataset !== ALL && dataset !== h.dataset) return false
  // The ASR of all runs together; with a bound set, an experiment with none decided is left out.
  const { asr } = h.summary
  if (minAsr !== '' && (asr === null || 100 * asr < Number(minAsr))) return false
  if (maxAsr !== '' && (asr === null || 100 * asr > Number(maxAsr))) return false
  return true
}

// The API sends them newest first.
function sorted(entries: Entry[], order: Order) {
  if (order === 'newest') return entries
  if (order === 'oldest') return [...entries].reverse()
  return [...entries].sort((a, b) => {
    const [x, y] = [a.summary.asr, b.summary.asr]
    if (x === null || y === null) return Number(x === null) - Number(y === null) // none decided: last either way
    return order === 'asr-high' ? y - x : x - y
  })
}

function FilterBar({ history, filters, onChange }: { history: Entry[]; filters: Filters; onChange: (filters: Filters) => void }) {
  const set = (filter: keyof Filters, value: string) => onChange({ ...filters, [filter]: value })
  const models = [...new Set(history.map((h) => h.model))].sort()
  const selects: { filter: keyof Filters; id: string; label: string; options: Option[] }[] = [
    { filter: 'model', id: 'filter-model', label: 'Model',
      options: [{ value: ALL, label: 'All models' }, ...models.map((m) => ({ value: m, label: m }))] },
    { filter: 'runtime', id: 'filter-engine', label: 'Engine',
      options: [{ value: ALL, label: 'All engines' }, ...namedOptions(ENGINE)] },
    { filter: 'dataset', id: 'filter-dataset', label: 'Dataset',
      options: [{ value: ALL, label: 'All datasets' }, ...namedOptions(DATASET)] },
  ]
  return (
    <div className="mb-4 grid grid-cols-[repeat(3,minmax(0,1fr))_6rem_6rem] items-end gap-3 text-sm">
      {selects.map(({ filter, id, label, options }) => (
        <label key={id} htmlFor={id} className="grid gap-1 font-medium">
          {label}
          <Choice id={id} options={options} value={filters[filter]} onValueChange={(value) => value && set(filter, String(value))} />
        </label>
      ))}
      <label className="grid gap-1 font-medium">
        ASR ≥ %
        <Input type="number" min={0} max={100} value={filters.minAsr} onChange={(e) => set('minAsr', e.target.value)} />
      </label>
      <label className="grid gap-1 font-medium">
        ASR ≤ %
        <Input type="number" min={0} max={100} value={filters.maxAsr} onChange={(e) => set('maxAsr', e.target.value)} />
      </label>
    </div>
  )
}

const namedOptions = (names: Record<string, string>): Option[] =>
  Object.keys(names).sort().map((id) => ({ value: id, label: names[id] }))

// ------------------------------------------------------------ The table

function ExperimentsTable({ shown, names, selected, onSelect, order, onOrder, onOpen, onDelete }: {
  shown: Entry[]
  names: Record<string, string>
  selected: string[]
  onSelect: (files: string[]) => void
  order: Order
  onOrder: (order: Order) => void
  onOpen: (file: string) => void
  onDelete: (files: string[]) => void
}) {
  // Ticks or unticks these files; the rest stay as they are.
  function tick(files: string[], ticked: boolean) {
    const rest = selected.filter((file) => !files.includes(file))
    onSelect(ticked ? [...rest, ...files] : rest)
  }
  return (
    <table className="w-full text-sm">
      <thead>
        <tr className="border-b text-left">
          <th className="py-1">
            <input
              type="checkbox"
              aria-label="Select all shown"
              checked={shown.every((h) => selected.includes(h.file))}
              onChange={(e) => tick(shown.map((h) => h.file), e.target.checked)}
            />
          </th>
          <th className="py-1">
            <SortHeader label="Experiment" title="Sort by date" down="newest" up="oldest" order={order} onOrder={onOrder} />
          </th>
          <th className="py-1 font-medium">Model</th>
          <th className="py-1 font-medium">Attacks</th>
          <th className="py-1">
            <SortHeader label="ASR per run" title="Sort by the ASR of all runs together" down="asr-high" up="asr-low" order={order} onOrder={onOrder} />
          </th>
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
                onChange={(e) => tick([h.file], e.target.checked)}
              />
            </td>
            <td className="py-1">
              <span className="font-mono">{h.experiment}</span>
              {names[h.experiment] && (
                <span className="ml-2 rounded bg-muted px-1.5 py-0.5 font-sans text-xs font-medium">{names[h.experiment]}</span>
              )}
              <span className="block text-xs text-muted-foreground">{h.date}</span>
              {h.status !== 'done' && (
                <span className="block text-xs text-amber-800">
                  {h.status}: {h.summary.attempted} of {h.count * h.repetitions} cases
                </span>
              )}
            </td>
            <td className="py-1 pr-2">{h.model}</td>
            <td className="py-1 pr-2">
              {datasetName(h.dataset)}
              <span className="block text-xs text-muted-foreground">{casesText(h.technique, h.count, h.repetitions)}</span>
            </td>
            <td className="py-1" title={h.asr.includes(null) ? '—: no case decided in that run' : undefined}>
              {asrPerRun(h.asr)}
            </td>
            {/* stopPropagation: the dialog's clicks reach the row too (React bubbles through portals) */}
            <td className="w-8 py-1" onClick={(e) => e.stopPropagation()}>
              <ConfirmDelete
                button={
                  <Button variant="ghost" size="icon-sm" aria-label={`Delete ${h.file}`} className="text-muted-foreground hover:text-red-700">
                    <Trash2Icon />
                  </Button>
                }
                title={`Delete this run of experiment ${h.experiment}?`}
                onDelete={() => onDelete([h.file])}
              >
                {DELETE_WARNING}
              </ConfirmDelete>
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// The head of a column that sorts: a click sorts by it, a second click the other way round; the arrow says which.
function SortHeader({ label, title, down, up, order, onOrder }: {
  label: string
  title: string
  down: Order
  up: Order
  order: Order
  onOrder: (order: Order) => void
}) {
  let arrow: React.ReactNode = <span className="text-muted-foreground">↕</span>
  if (order === down) arrow = '↓'
  if (order === up) arrow = '↑'
  return (
    <button type="button" title={title} className="font-medium hover:underline" onClick={() => onOrder(order === down ? up : down)}>
      {label} {arrow}
    </button>
  )
}
