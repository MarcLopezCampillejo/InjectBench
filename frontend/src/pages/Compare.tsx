import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { StatsTable } from '@/components/StatsTable'
import { DATASET, asrText, ciText } from '@/lib/format'
import type { Entry } from '@/types'

// ASR of each experiment (a row, named by its model) on each dataset (a column), with its 95 % interval.
// One row per experiment, not per model: two of the same model cannot be merged without recomputing the interval.
function Matrix({ entries }: { entries: Entry[] }) {
  const datasets = [...new Set(entries.flatMap((h) => Object.keys(h.summary.by_dataset ?? {})))].sort()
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
  if (entries.length < 2) return <p className="text-muted-foreground">Tick two or more experiments to compare them.</p>
  return (
    <Card>
      <CardHeader>
        <CardTitle>Comparison</CardTitle>
        <CardDescription>All runs of each experiment together</CardDescription>
      </CardHeader>
      <CardContent>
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
  )
}
