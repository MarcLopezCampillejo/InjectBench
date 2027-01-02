import { useEffect, useRef, useState } from 'react'
import type { AttackResult, Job } from '@/types'

export const isActive = (job: Job) => ['queued', 'loading', 'running'].includes(job.status)
// A job's id starts again at 1 when the API restarts: with its start it names one run only.
const jobKey = (job: Job) => `${job.id}-${job.started}`

// The queue of the API, asked every second: after a reload of the page it is there again. rows: the answers so far
// of the job running. onNew: jobs were queued since the last look, maybe from the CLI or another tab; onEnd: one
// ended while the page was open. Both are kept from the first render: they may use only refs and setters.
export function useJobs({ onNew, onEnd }: { onNew: () => void; onEnd: (job: Job, all: Job[]) => void }) {
  const [jobs, setJobs] = useState<Job[]>([]) // also what it ran since it started
  const [rows, setRows] = useState<AttackResult[]>([])
  const live = useRef<{ key: string; rows: AttackResult[] }>({ key: '', rows: [] }) // whose answers rows are
  const wasActive = useRef<Record<number, boolean>>({}) // each job at the last look

  async function refresh() {
    const list: Job[] = await (await fetch('/api/jobs')).json()
    let anyNew = false
    for (const job of list) {
      const before = wasActive.current[job.id] // undefined: not seen yet
      if (before && !isActive(job)) onEnd(job, list)
      if (before === undefined || (!before && isActive(job))) anyNew = true
      wasActive.current[job.id] = isActive(job)
    }
    if (anyNew) onNew()
    setJobs(list)
    const running = list.find((job) => job.status === 'running')
    if (running) await refreshRows(running)
  }

  async function refreshRows(job: Job) {
    if (jobKey(job) !== live.current.key) {
      live.current = { key: jobKey(job), rows: [] }
      setRows([]) // not the last job's answers under this one's title
    }
    const since = live.current.rows.length
    const answer = await (await fetch(`/api/jobs/${job.id}?since=${since}`)).json()
    if (answer.rows.length) {
      live.current.rows = [...live.current.rows, ...answer.rows]
      setRows(live.current.rows)
    }
  }

  // The next look waits for this one to end.
  useEffect(() => {
    let stop = false
    let timer = 0
    async function poll() {
      try {
        await refresh()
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

  const running = jobs.find((job) => job.status === 'running')
  const isLive = running && jobKey(running) === live.current.key
  return { jobs, rows: isLive ? rows : [], refresh }
}
