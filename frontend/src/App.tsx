import { useEffect, useRef, useState } from 'react'
import { toast } from 'sonner'
import { Toaster } from '@/components/ui/sonner'
import { Tabs, TabsContent, TabsList, TabsTrigger } from '@/components/ui/tabs'
import { apiError, send } from '@/lib/api'
import { asrPerRun, gb, plural } from '@/lib/format'
import { isActive, useJobs } from '@/lib/useJobs'
import { Attacks } from '@/pages/Attacks'
import { Experiments } from '@/pages/Experiments'
import { Models } from '@/pages/Models'
import { NewExperiment } from '@/pages/NewExperiment'
import { Queue } from '@/pages/Queue'
import type { Entry, Hardware, Job, Presets, Report } from '@/types'

// The sections, and what more than one of them shows: the queue of the API, the presets, the experiments run and
// the ones ticked to compare.
function App() {
  const [tab, setTab] = useState('run')
  const [presets, setPresets] = useState<Presets>({ models: {}, attacks: {} })
  const [history, setHistory] = useState<Entry[]>([])
  const [hardware, setHardware] = useState<Hardware | null>(null) // this PC, under the title
  const [stale, setStale] = useState(false) // the API runs older code than the folder's: restart it

  // Run
  const [start, setStart] = useState({ model: 'new', attacks: 'new', n: 0 }) // its first presets; n remounts it on each Load into Run
  const [pick, setPick] = useState<{ attacks: string; n: number } | null>(null) // Use in Run, from Attacks
  const [modelsVersion, setModelsVersion] = useState(0) // up when Models downloads or deletes one
  const batch = useRef<number[]>([]) // jobs of the last Run: with several models, compared once all end

  // Results and Attacks
  const [opened, setOpened] = useState<Report | null>(null) // the experiment shown in Results
  const [selected, setSelected] = useState<string[]>([]) // files ticked in Results, to compare
  const [comparing, setComparing] = useState(false) // Results shows the ticked experiments side by side
  const [attacksOpened, setAttacksOpened] = useState<string | null>(null) // the preset shown in Attacks

  const queue = useJobs({
    onNew: () => {
      refreshPresets()
      refreshHistory() // it may have ended already
    },
    onEnd: tellEnd,
  })
  const active = queue.jobs.filter(isActive)
  const current = active.find((job) => job.status !== 'queued')

  // On start; each run refreshes them again, as it may save presets and adds an experiment.
  useEffect(() => {
    refreshPresets()
    refreshHistory()
    refreshHardware()
  }, [])

  // On start and on coming back to the page (after editing code or a pull). An API without /api/status is older still.
  useEffect(() => {
    async function check() {
      try {
        const response = await fetch('/api/status')
        setStale(!response.ok || (await response.json()).stale)
      } catch {
        // the API is off
      }
    }
    check()
    window.addEventListener('focus', check)
    return () => window.removeEventListener('focus', check)
  }, [])

  // The title of the page shows the progress, to follow it from another tab of the browser.
  useEffect(() => {
    if (!current) document.title = 'InjectBench'
    else if (current.status === 'loading') document.title = 'Loading… · InjectBench'
    else document.title = `${Math.floor((100 * current.done) / current.total)} % · InjectBench`
  }, [current?.status, current?.done])

  async function refreshPresets() {
    setPresets(await (await fetch('/api/presets')).json())
  }

  async function refreshHistory() {
    setHistory(await (await fetch('/api/experiments')).json())
  }

  // With the size of each model: again after Models downloads or deletes one.
  async function refreshHardware() {
    const response = await fetch('/api/hardware')
    setHardware(response.ok ? await response.json() : null)
  }

  // ------------------------------------------------------------ The queue

  // A toast for a job that ended while the page was open. Called by useJobs: only refs and setters here.
  function tellEnd(job: Job, all: Job[]) {
    refreshHistory()
    // Several models in the last Run: ticked to compare once the last one ends.
    const mine = all.filter((j) => batch.current.includes(j.id))
    const batchEnded = mine.length > 1 && mine.includes(job) && !mine.some(isActive)
    if (batchEnded) setSelected(mine.flatMap((j) => (j.file ? [j.file] : [])))

    let action
    if (batchEnded) action = { label: 'Compare', onClick: openComparison }
    else if (job.file) action = { label: 'Open', onClick: () => openExperiment(job.file!) }

    const asr = job.asr ? ` · ASR ${asrPerRun(job.asr)}` : ''
    const ending = job.status === 'done' ? 'finished' : job.status
    const message = `Experiment ${job.experiment} ${ending}${job.file ? asr : ' · nothing saved'}`
    const options = { description: job.error ?? undefined, action, duration: 10000 }
    if (job.status === 'done') toast.success(message, options)
    else if (job.status === 'failed') toast.error(message, options)
    else toast.info(message, options)
  }

  function queued(jobs: Job[]) {
    batch.current = jobs.map((job) => job.id)
    refreshPresets() // Run may have saved new presets
    queue.refresh()
  }

  async function cancelJob(job: Job) {
    const response = await fetch(`/api/jobs/${job.id}`, { method: 'DELETE' })
    if (!response.ok) return toast.error(`Not cancelled: ${await apiError(response)}`)
    queue.refresh()
  }

  // What a saved run lacks, to the queue: its report changes there, so it is closed.
  async function continueExperiment(file: string) {
    const response = await fetch(`/api/experiments/${file}/continue`, { method: 'POST' })
    if (!response.ok) return toast.error(`Not continued: ${await apiError(response)}`)
    setOpened(null)
    setTab('run')
    queue.refresh()
  }

  // ------------------------------------------------------------ The experiments run

  async function openExperiment(file: string) {
    setOpened(await (await fetch(`/api/experiments/${file}`)).json())
    setTab('results')
    window.scrollTo(0, 0) // the detail replaces the list: start at its top, not where the row was
  }

  function openComparison() {
    setOpened(null)
    setComparing(true)
    setTab('results')
  }

  async function nameExperiment(number: string, name: string) {
    const response = await fetch(`/api/experiments/${number}/name`, send({ name }, 'PUT'))
    if (!response.ok) return toast.error(`Name not saved: ${await apiError(response)}`)
    setPresets(await response.json())
    toast.success(name.trim() ? `Experiment ${number} named “${name.trim()}”` : `Experiment ${number} has no name now`)
  }

  // A report as saved after a review: in its detail, and its ASR in the history.
  function reviewed(report: Report) {
    setOpened((o) => (o?.file === report.file ? report : o))
    refreshHistory()
  }

  async function deleteExperiments(files: string[]) {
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

  // ------------------------------------------------------------ From one section to another

  // Both presets of an experiment into Run, to repeat it or run a variation. Its number is the model preset id
  // followed by the 4-digit attacks preset id (experiment_number in storage.py).
  function loadExperiment(number: string) {
    const model = String(Math.floor(Number(number) / 10000))
    const attacks = String(Number(number) % 10000)
    if (!presets.models[model] || !presets.attacks[attacks]) {
      return toast.error(`Experiment ${number} does not exist: no model preset #${model} with attacks preset #${attacks}`)
    }
    setStart(({ n }) => ({ model, attacks, n: n + 1 }))
    setPick(null) // the remounted form starts from start, not from an earlier Use in Run
    setTab('run')
  }

  // An attacks preset into Run: only its Attacks card changes, the model card keeps what it has.
  function loadAttacks(id: string) {
    setPick((p) => ({ attacks: id, n: (p?.n ?? 0) + 1 }))
    setTab('run')
  }

  function showAttacks(id: string) {
    setAttacksOpened(id)
    setTab('attacks')
    window.scrollTo(0, 0)
  }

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
            {hardware && <ThisPC hardware={hardware} />}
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
            onQueued={queued}
          />
          <Queue active={active} live={queue.rows} onCancel={cancelJob} />
        </TabsContent>
        <TabsContent value="results">
          <Experiments
            history={history}
            names={presets.names?.experiments ?? {}}
            selected={selected}
            onSelect={setSelected}
            opened={opened}
            comparing={comparing}
            onOpen={openExperiment}
            onBack={() => (opened ? setOpened(null) : setComparing(false))}
            onCompare={() => setComparing(true)}
            onLoad={loadExperiment}
            onContinue={continueExperiment}
            onAttacks={showAttacks}
            onDelete={deleteExperiments}
            onName={nameExperiment}
            onChange={reviewed}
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
            onExperiment={openExperiment}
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

function ThisPC({ hardware }: { hardware: Hardware }) {
  const gpus = hardware.gpus.map((gpu) => `${gpu.name} (${gb(gpu.memory)})`).join(', ')
  return (
    <p className="text-xs text-muted-foreground">
      {gpus || 'No NVIDIA GPU detected'} · {hardware.cpu ?? 'CPU'}, {hardware.threads} threads · {gb(hardware.memory)} RAM
    </p>
  )
}

export default App
