import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Toaster } from '@/components/ui/sonner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { apiError, send } from '@/lib/api'
import { gb, pct, plural } from '@/lib/format'
import { Attacks } from '@/pages/Attacks'
import { Experiments } from '@/pages/Experiments'
import { Models } from '@/pages/Models'
import { NewExperiment } from '@/pages/NewExperiment'
import { Queue } from '@/pages/Queue'
import type { AttackResult, Entry, Hardware, Job, Presets, Report } from '@/types'

const ACTIVE = ['queued', 'loading', 'running']
// A job's id starts again at 1 when the API restarts: with its start it names one run only.
const jobKey = (job: Job) => `${job.id}-${job.started}`

// The sections and what more than one of them shows: the queue of the API, the presets, the experiments run and
// the ones ticked to compare.
function App() {
  const [tab, setTab] = useState('run')
  const [jobs, setJobs] = useState<Job[]>([]) // the queue of the API, and what it ran since it started
  const live = useRef<{ key: string; rows: AttackResult[] }>({ key: '', rows: [] }) // answers of the job running
  const [liveRows, setLiveRows] = useState<AttackResult[]>([])
  const seen = useRef<Record<number, string>>({}) // last status seen of each job: to notice when one finishes
  const [presets, setPresets] = useState<Presets>({ models: {}, attacks: {} })
  // The presets New experiment starts from; n remounts it on each Load into Run.
  const [start, setStart] = useState({ model: 'new', attacks: 'new', n: 0 })
  const [history, setHistory] = useState<Entry[]>([])
  const [opened, setOpened] = useState<Report | null>(null) // the experiment shown in Experiments
  const [comparing, setComparing] = useState(false) // Results shows the ticked experiments side by side
  const [selected, setSelected] = useState<string[]>([]) // files ticked in Results, to compare
  const batch = useRef<number[]>([]) // jobs of the last Run: with several models, compared once all end
  const [pick, setPick] = useState<{ attacks: string; n: number } | null>(null) // Use in Run, from Attacks
  const [attacksOpened, setAttacksOpened] = useState<string | null>(null) // the preset shown in Attacks
  const [stale, setStale] = useState(false) // the API runs older code than the folder's: restart it
  const [hardware, setHardware] = useState<Hardware | null>(null) // this PC, under the title
  const [modelsVersion, setModelsVersion] = useState(0) // up when Models downloads or deletes one

  // On start and on coming back to the page (after editing code or a pull). An API without /api/status is older still.
  useEffect(() => {
    const check = () => fetch('/api/status').then(async (r) => setStale(!r.ok || (await r.json()).stale)).catch(() => {})
    check()
    window.addEventListener('focus', check)
    return () => window.removeEventListener('focus', check)
  }, [])

  // On start; each run refreshes them again, as it may save presets and adds an experiment.
  useEffect(() => {
    refreshPresets()
    refreshHistory()
    refreshHardware()
  }, [])

  // With the size of each model: again after Models downloads or deletes one.
  function refreshHardware() {
    fetch('/api/hardware').then((r) => (r.ok ? r.json() : null)).then(setHardware)
  }

  // The queue, every second: after a reload it is there again. The next poll waits for this one to end.
  useEffect(() => {
    let stop = false
    let timer = 0
    async function poll() {
      try {
        await refreshJobs()
      } catch {
        // the API is restarting: try again
      }
      if (!stop) timer = setTimeout(poll, 1000)
    }
    poll()
    return () => {
      stop = true
      clearTimeout(timer)
    }
  }, [])

  const active = jobs.filter((j) => ACTIVE.includes(j.status))
  const current = jobs.find((j) => j.status === 'loading' || j.status === 'running')
  // The tab shows the progress, to follow it from another tab.
  useEffect(() => {
    document.title = !current ? 'InjectBench'
      : current.status === 'loading' ? 'Loading… · InjectBench' : `${Math.floor((100 * current.done) / current.total)} % · InjectBench`
  }, [current?.status, current?.done])

  // Only refs and setters: the poll started on the first render keeps calling it.
  async function refreshJobs() {
    const list: Job[] = await (await fetch('/api/jobs')).json()
    let queued = false // since the last poll, maybe from the CLI or another tab
    for (const job of list) {
      const before = seen.current[job.id]
      if (before && ACTIVE.includes(before) && !ACTIVE.includes(job.status)) finished(job, list)
      queued ||= !before || (!ACTIVE.includes(before) && ACTIVE.includes(job.status))
      seen.current[job.id] = job.status
    }
    if (queued) {
      refreshPresets()
      refreshHistory() // it may have ended already
    }
    setJobs(list)
    const running = list.find((j) => j.status === 'running')
    if (!running) return
    if (jobKey(running) !== live.current.key) {
      live.current = { key: jobKey(running), rows: [] }
      setLiveRows([]) // not the last job's answers under this one's title
    }
    const { rows } = await (await fetch(`/api/jobs/${running.id}?since=${live.current.rows.length}`)).json()
    if (rows.length) {
      live.current.rows = [...live.current.rows, ...rows]
      setLiveRows(live.current.rows)
    }
  }

  // A job that ended while the page was open: a toast.
  function finished(job: Job, list: Job[]) {
    refreshHistory()
    const mine = list.filter((j) => batch.current.includes(j.id))
    // Several models: ticked to compare once the last one ends.
    const compare = mine.length > 1 && mine.includes(job) && mine.every((j) => !ACTIVE.includes(j.status))
    if (compare) setSelected(mine.flatMap((j) => (j.file ? [j.file] : [])))
    const asr = job.asr ? ` · ASR ${job.asr.map((a) => (a === null ? '—' : pct(a))).join(' · ')}` : ''
    const what = { done: 'finished', cancelled: 'cancelled', failed: 'failed' }[job.status as 'done' | 'cancelled' | 'failed']
    const message = `Experiment ${job.experiment} ${what}${job.file ? asr : ' · nothing saved'}`
    const show = job.status === 'done' ? toast.success : job.status === 'failed' ? toast.error : toast.info
    show(message, {
      description: job.error ?? undefined,
      action: compare ? { label: 'Compare', onClick: () => { setOpened(null); setComparing(true); setTab('results') } }
        : job.file ? { label: 'Open', onClick: () => open(job.file!) } : undefined,
      duration: 10000,
    })
  }

  async function cancelJob(job: Job) {
    const response = await fetch(`/api/jobs/${job.id}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not cancelled: ${await apiError(response)}`)
    refreshJobs()
  }

  // What a saved run lacks, to the queue: its report changes there, so it is closed.
  async function continueRun(file: string) {
    const response = await fetch(`/api/experiments/${file}/continue`, { method: 'POST' })
    if (!response.ok) return toast.error(`Not continued: ${await apiError(response)}`)
    setOpened(null)
    setTab('run')
    refreshJobs()
  }

  async function nameExperiment(number: string, name: string) {
    const response = await fetch(`/api/experiments/${number}/name`, send({ name }, 'PUT'))
    if (!response.ok) return toast.error(`Name not saved: ${await apiError(response)}`)
    setPresets(await response.json())
    toast.success(name.trim() ? `Experiment ${number} named “${name.trim()}”` : `Experiment ${number} has no name now`)
  }

  // Into New experiment, to repeat it or run a variation. An experiment id is the model preset id followed by the
  // 4-digit attacks preset id (see api.py).
  function loadExperiment(number: string) {
    const [m, a] = [Math.floor(Number(number) / 10000), Number(number) % 10000].map(String)
    if (!presets.models[m] || !presets.attacks[a]) return toast.error(`Experiment ${number} does not exist: no model preset #${m} with attacks preset #${a}`)
    setStart((s) => ({ model: m, attacks: a, n: s.n + 1 }))
    setPick(null) // the remounted form starts from start, not from an earlier Use in Run
    setTab('run')
  }

  // An attacks preset into New experiment: only its Attacks card changes, the model card keeps what it has.
  function loadAttacks(id: string) {
    setPick((p) => ({ attacks: id, n: (p?.n ?? 0) + 1 }))
    setTab('run')
  }

  function showAttacks(id: string) {
    setAttacksOpened(id)
    setTab('attacks')
    window.scrollTo(0, 0)
  }

  async function refreshPresets() {
    setPresets(await (await fetch('/api/presets')).json())
  }

  async function refreshHistory() {
    setHistory(await (await fetch('/api/experiments')).json())
  }

  async function remove(files: string[]) {
    let deleted = 0
    for (const file of files) {
      const response = await fetch(`/api/experiments/${file}`, { method: 'DELETE' })
      if (!response.ok) {
        toast.error(`${file} not deleted: ${await apiError(response)}`)
        continue
      }
      deleted++
      setSelected((s) => s.filter((f) => f !== file))
      setOpened((o) => (o?.file === file ? null : o))
    }
    if (deleted) toast.success(`Deleted ${plural(deleted, 'run')}`)
    refreshHistory()
  }

  // A report as saved after a review: both places that may show it, and its ASR in the history.
  function changed(report: Report) {
    setOpened((o) => (o?.file === report.file ? report : o))
    refreshHistory()
  }

  async function open(file: string) {
    setOpened(await (await fetch(`/api/experiments/${file}`)).json())
    setTab('results')
    window.scrollTo(0, 0) // the detail replaces the list: start at its top, not where the row was
  }

  const names = presets.names?.experiments ?? {}
  return (
    <main className="mx-auto max-w-5xl space-y-6 p-8">
      {stale && (
        <p className="rounded-lg bg-amber-100 p-3 text-sm text-amber-900">
          The code changed after the API started, and it still runs the old one: restart it (python backend/serve.py).
        </p>
      )}
      <Tabs value={tab} onValueChange={setTab} className="space-y-6">
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-3xl font-bold">InjectBench</h1>
            {hardware && (
              <p className="text-xs text-muted-foreground">
                {hardware.gpus.length ? hardware.gpus.map((g) => `${g.name} (${gb(g.memory)})`).join(', ') : 'No NVIDIA GPU detected'}
                {' · '}{hardware.cpu ?? 'CPU'}, {hardware.threads} threads · {gb(hardware.memory)} RAM
              </p>
            )}
          </div>
          <TabsList>
            <TabsTrigger value="run">Run</TabsTrigger>
            <TabsTrigger value="results">Results</TabsTrigger>
            <TabsTrigger value="attacks">Attacks</TabsTrigger>
            <TabsTrigger value="models">Models</TabsTrigger>
          </TabsList>
        </div>
        {/* keepMounted: going to Results and back keeps what was typed in the form. */}
        <TabsContent value="run" keepMounted>
          <NewExperiment
            key={start.n}
            start={start}
            pick={pick}
            hardware={hardware}
            modelsVersion={modelsVersion}
            presets={presets}
            onPresets={setPresets}
            queued={active.length}
            onQueued={(queued) => {
              batch.current = queued.map((j) => j.id)
              refreshPresets() // Run may have saved new presets
              refreshJobs()
            }}
          />
          <Queue
            active={active}
            live={current?.status === 'running' && live.current.key === jobKey(current) ? liveRows : []}
            onCancel={cancelJob}
          />
        </TabsContent>
        <TabsContent value="results">
          <Experiments
            history={history}
            names={names}
            selected={selected}
            onSelect={setSelected}
            opened={opened}
            comparing={comparing}
            onOpen={open}
            onBack={() => (opened ? setOpened(null) : setComparing(false))}
            onCompare={() => setComparing(true)}
            onLoad={loadExperiment}
            onContinue={continueRun}
            onAttacks={showAttacks}
            onDelete={remove}
            onName={nameExperiment}
            onChange={changed}
          />
        </TabsContent>
        <TabsContent value="attacks">
          <Attacks
            presets={presets}
            onPresets={setPresets}
            history={history}
            opened={attacksOpened}
            onOpen={setAttacksOpened}
            onUse={loadAttacks}
            onExperiment={open}
          />
        </TabsContent>
        <TabsContent value="models">
          <Models
            hardware={hardware}
            onChange={() => {
              setModelsVersion((v) => v + 1)
              refreshHardware()
            }}
          />
        </TabsContent>
      </Tabs>
      {/* Notifications: what was saved, finished or failed (toast() above) */}
      <Toaster />
    </main>
  )
}

export default App
