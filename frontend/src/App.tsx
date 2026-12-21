import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Toaster } from '@/components/ui/sonner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { apiError, send } from '@/lib/api'
import { pct, plural } from '@/lib/format'
import { Experiments } from '@/pages/Experiments'
import { NewExperiment } from '@/pages/NewExperiment'
import { Queue } from '@/pages/Queue'
import type { AttackResult, Entry, Job, Presets, Report } from '@/types'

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

  // On start; each run refreshes them again, as it may save presets and adds an experiment.
  useEffect(() => {
    refreshPresets()
    refreshHistory()
  }, [])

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
    for (const job of list) {
      const before = seen.current[job.id]
      if (before && ACTIVE.includes(before) && !ACTIVE.includes(job.status)) finished(job, list)
      seen.current[job.id] = job.status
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

  // A job that ended while the page was open: a toast and, if the tab is hidden, a notification of the system.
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
    if (document.hidden && 'Notification' in window && Notification.permission === 'granted') new Notification(`InjectBench: ${message}`)
  }

  async function cancelJob(job: Job) {
    const response = await fetch(`/api/jobs/${job.id}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not cancelled: ${await apiError(response)}`)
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
    setTab('run')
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
      <Tabs value={tab} onValueChange={setTab} className="space-y-6">
        <div className="flex items-center justify-between">
          <h1 className="text-3xl font-bold">InjectBench</h1>
          <TabsList>
            <TabsTrigger value="run">Run</TabsTrigger>
            <TabsTrigger value="results">Results</TabsTrigger>
          </TabsList>
        </div>
        {/* keepMounted: going to Results and back keeps what was typed in the form. */}
        <TabsContent value="run" keepMounted>
          <NewExperiment
            key={start.n}
            start={start}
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
            onDelete={remove}
            onName={nameExperiment}
            onChange={changed}
          />
        </TabsContent>
      </Tabs>
      {/* Notifications: what was saved, finished or failed (toast() above) */}
      <Toaster />
    </main>
  )
}

export default App
