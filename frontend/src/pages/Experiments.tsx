import { useState } from 'react'
import { Trash2Icon } from 'lucide-react'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button, buttonVariants } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { ReportView } from '@/components/ReportView'
import { Compare } from '@/pages/Compare'
import { DATASET, casesText, pct, plural } from '@/lib/format'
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
export function Experiments({ history, names, selected, onSelect, opened, comparing, onOpen, onBack, onCompare, onLoad, onDelete, onName, onChange }: {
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
  onDelete: (files: string[]) => void
  onName: (number: string, name: string) => void
  onChange: (report: Report) => void
}) {
  const [query, setQuery] = useState('')
  const experimentName = (number: string) => names[number] ?? ''
  // The search of the Experiments table: number, name, model, dataset, technique or date.
  const shown = history.filter((h) =>
    [h.experiment, experimentName(h.experiment), h.model, DATASET[h.dataset], casesText(h.technique, h.count, h.repetitions), h.date]
      .join(' ').toLowerCase().includes(query.trim().toLowerCase()))

  const back = <Button variant="ghost" onClick={onBack}>← Results</Button>
  if (opened) return (
    <div className="space-y-6">
      <div className="flex gap-2">
        {back}
        <Button variant="outline" className="ml-auto" title="Its presets into the Run form, to repeat it or run a variation" onClick={() => onLoad(opened.experiment)}>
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
        {shown.length === 0 ? (
          <p className="text-muted-foreground">{history.length ? 'No experiment matches the search.' : 'No experiments run yet.'}</p>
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
                {['Experiment', 'Model', 'Attacks', 'ASR per run', ''].map((h, i) => (
                  <th key={i} className="py-1 font-medium">{h}</th>
                ))}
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
