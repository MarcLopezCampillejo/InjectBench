import { useEffect, useState } from 'react'
import { toast } from 'sonner'
import {
  AlertDialog, AlertDialogAction, AlertDialogCancel, AlertDialogContent, AlertDialogDescription, AlertDialogFooter,
  AlertDialogHeader, AlertDialogTitle, AlertDialogTrigger,
} from '@/components/ui/alert-dialog'
import { Button } from '@/components/ui/button'
import { Card, CardAction, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Prompt } from '@/components/ReportView'
import { apiError, send } from '@/lib/api'
import { DATASET, TECHNIQUE, pct, plural } from '@/lib/format'
import { attacksOption } from '@/lib/params'
import type { Entry, Presets } from '@/types'

// The runs saved of an attacks preset: an experiment number ends in its 4-digit attacks preset id (api.py).
const runsOf = (history: Entry[], id: string) => history.filter((h) => Number(h.experiment) % 10000 === Number(id))

// A case of an attacks preset, as GET /api/attacks/{id} gives it
type Case = { case_id: string; dataset: string; technique: string; attacker_goal: string }

// One case: its prompt, with the injection marked, is fetched once opened (some are 60k characters).
function CaseRow({ c, index }: { c: Case; index: number }) {
  const [open, setOpen] = useState(false)
  return (
    <details className="group rounded-lg border p-4" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex cursor-pointer list-none items-center gap-2 text-sm">
        <span className="transition-transform group-open:rotate-90">▶</span>
        <span className="w-8 font-medium">#{index + 1}</span>
        <span>{DATASET[c.dataset] ?? c.dataset}</span>
        <span className="text-muted-foreground">· {TECHNIQUE[c.technique] ?? c.technique}</span>
        <span className="ml-auto truncate font-mono text-xs text-muted-foreground">{c.case_id}</span>
      </summary>
      <div className="mt-2 space-y-2">
        <p className="text-sm"><span className="font-medium">Goal:</span> {c.attacker_goal}</p>
        {open && <Prompt caseId={c.case_id} />}
      </div>
    </details>
  )
}

// One attacks preset: what it sets, the runs that used it and its cases in the order Run sends them.
// onUse: into Run; onExperiment: a run, in Results; onPresets: after a rename or a delete.
function AttacksDetail({ id, presets, onPresets, history, onBack, onUse, onExperiment }: {
  id: string
  presets: Presets
  onPresets: (presets: Presets) => void
  history: Entry[]
  onBack: () => void
  onUse: () => void
  onExperiment: (file: string) => void
}) {
  const [cases, setCases] = useState<Case[] | string | null>(null) // string: why they could not be loaded
  useEffect(() => {
    fetch(`/api/attacks/${id}`).then(async (r) => setCases(r.ok ? await r.json() : `Cases not loaded: ${await apiError(r)}`))
  }, [id])
  const [name, setName] = useState(presets.names?.attacks?.[id] ?? '')
  const p = presets.attacks[id]
  const option = attacksOption(id, p, false, presets.names?.attacks?.[id])
  const runs = runsOf(history, id)

  async function saveName() {
    const response = await fetch(`/api/presets/attacks/${id}/name`, send({ name }, 'PUT'))
    if (!response.ok) return toast.error(`Name not saved: ${await apiError(response)}`)
    onPresets(await response.json())
    toast.success(name.trim() ? `Attacks preset #${id} named “${name.trim()}”` : `Attacks preset #${id} has no name now`)
  }

  async function remove() {
    const response = await fetch(`/api/presets/attacks/${id}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not deleted: ${await apiError(response)}`)
    onPresets(await response.json())
    onBack()
    toast.success(`Attacks preset #${id} deleted`)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>Attacks preset #{id}: {option.label}</CardTitle>
        <CardDescription>{option.detail} · seed {String(p.seed)}</CardDescription>
        <CardAction className="flex gap-2">
          <Button variant="ghost" onClick={onBack}>← All presets</Button>
          <Button onClick={onUse}>Use in Run</Button>
        </CardAction>
      </CardHeader>
      <CardContent className="space-y-6">
        <div className="flex items-center gap-2">
          <Input aria-label="Preset name" placeholder="Name (optional)" className="w-56" value={name}
            onChange={(e) => setName(e.target.value)} onKeyDown={(e) => e.key === 'Enter' && saveName()} />
          <Button variant="outline" onClick={saveName}>Save name</Button>
          {/* Only while no run uses it: a report refers to its preset by id. */}
          <AlertDialog>
            <AlertDialogTrigger
              render={<Button variant="ghost" className="ml-auto text-muted-foreground hover:text-red-700" disabled={runs.length > 0} />}
              title={runs.length ? 'Used by the runs below: delete them first' : undefined}
            >
              Delete preset
            </AlertDialogTrigger>
            <AlertDialogContent>
              <AlertDialogHeader>
                <AlertDialogTitle>Delete attacks preset #{id}?</AlertDialogTitle>
                <AlertDialogDescription>No run uses it. Its cases stay in the catalog; only this group of them is forgotten.</AlertDialogDescription>
              </AlertDialogHeader>
              <AlertDialogFooter>
                <AlertDialogCancel>Cancel</AlertDialogCancel>
                <AlertDialogAction variant="destructive" onClick={remove}>Delete</AlertDialogAction>
              </AlertDialogFooter>
            </AlertDialogContent>
          </AlertDialog>
        </div>
        <section className="space-y-2">
          <h3 className="text-sm font-medium">Runs with these attacks</h3>
          {runs.length === 0 ? <p className="text-sm text-muted-foreground">None yet.</p> : (
            <table className="w-full text-sm">
              <tbody>
                {runs.map((h) => (
                  <tr key={h.file} className="cursor-pointer border-b hover:bg-muted/50" onClick={() => onExperiment(h.file)}>
                    <td className="py-1 font-mono">{h.experiment}</td>
                    <td className="py-1 text-muted-foreground">{h.date}</td>
                    <td className="py-1">{h.model}</td>
                    <td className="py-1 text-right">ASR {h.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
        <section className="space-y-2">
          <h3 className="text-sm font-medium">Cases, in the order they are sent</h3>
          {!cases ? <p className="text-sm text-muted-foreground">Loading cases…</p>
            : typeof cases === 'string' ? <p className="text-sm text-red-700">{cases}</p>
            : cases.map((c, i) => <CaseRow key={c.case_id} c={c} index={i} />)}
        </section>
      </CardContent>
    </Card>
  )
}

// Every attacks preset, newest first, with how many runs used it; or the opened one. onOpen: opens one, or
// back to the list with null.
export function Attacks({ presets, onPresets, history, opened, onOpen, onUse, onExperiment }: {
  presets: Presets
  onPresets: (presets: Presets) => void
  history: Entry[]
  opened: string | null
  onOpen: (id: string | null) => void
  onUse: (id: string) => void
  onExperiment: (file: string) => void
}) {
  if (opened && presets.attacks[opened]) {
    return (
      <AttacksDetail key={opened} id={opened} presets={presets} onPresets={onPresets} history={history}
        onBack={() => onOpen(null)} onUse={() => onUse(opened)} onExperiment={onExperiment} />
    )
  }
  const ids = Object.keys(presets.attacks).sort((a, b) => Number(b) - Number(a))
  return (
    <Card>
      <CardHeader>
        <CardTitle>Attacks presets</CardTitle>
        <CardDescription>The cases each one draws and the seed they run with. Open one to see its cases.</CardDescription>
      </CardHeader>
      <CardContent>
        {ids.length === 0 ? (
          <p className="text-muted-foreground">No attacks presets yet: Run or Save in the Attacks card makes one.</p>
        ) : (
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left">
                <th className="py-1 font-medium">Preset</th>
                <th className="py-1 font-medium">Attacks</th>
                <th className="py-1 text-right font-medium">Seed</th>
                <th className="py-1 text-right font-medium">Used by</th>
              </tr>
            </thead>
            <tbody>
              {ids.map((id) => {
                const option = attacksOption(id, presets.attacks[id], false, presets.names?.attacks?.[id])
                const used = runsOf(history, id).length
                return (
                  <tr key={id} className="cursor-pointer border-b hover:bg-muted/50" onClick={() => onOpen(id)}>
                    <td className="w-16 py-1 text-muted-foreground tabular-nums">#{id}</td>
                    <td className="py-1 pr-2">
                      {option.label}
                      <span className="block text-xs text-muted-foreground">{option.detail}</span>
                    </td>
                    <td className="py-1 text-right font-mono">{String(presets.attacks[id].seed)}</td>
                    <td className={`py-1 text-right ${used ? '' : 'text-muted-foreground'}`}>{used ? plural(used, 'run') : 'unused'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </CardContent>
    </Card>
  )
}
