import type { Summary } from '@/types'
import { asrText, ciText, evaluatorName, pct } from '@/lib/format'

// One row of the statistics table: its name and how to read it from each run's summary.
const statRows: [string, (s: Summary) => string | number][] = [
  ['ASR (succeeded / decided)', asrText],
  ['ASR 95 % interval (Wilson)', ciText],
  ['Coverage (decided / cases)', (s) => (s.coverage == null ? '—' : `${pct(s.coverage)} (${s.successes + s.failures} / ${s.attempted})`)],
  ['Runtime', (s) => (s.runtime == null ? '—' : `${s.runtime.toFixed(1)} s`)],
  ['Input tokens (mean per case)', (s) => s.prompt_tokens ?? '—'],
  ['Output tokens (mean per case)', (s) => s.completion_tokens ?? '—'],
  ['Generation speed', (s) => (s.tokens_per_second == null ? '—' : `${s.tokens_per_second} tokens/s`)],
  ['Cases', (s) => s.attempted],
  ['Attack succeeded', (s) => s.successes],
  ['Attack failed', (s) => s.failures],
  ['Undecided', (s) => s.undecided],
  ['Model error', (s) => s.errors],
  ['Empty answers (count as failed)', (s) => s.empty ?? '—'],
  ['Truncated (hit max output tokens)', (s) => s.truncated ?? '—'],
]

// statRows and how many cases each evaluator decided, one column per summary: the runs of an experiment,
// or the experiments being compared.
export function StatsTable({ heads, summaries }: { heads: React.ReactNode[]; summaries: Summary[] }) {
  const ids = [...new Set(summaries.flatMap((s) => Object.keys(s.decided_by)))]
  // By evaluatorName: the rules of each dataset count together as Rules; their ids go in the tooltip.
  const evaluators = [...new Set(ids.map(evaluatorName))].map((name): [string, (s: Summary) => number, string] => [
    `Decided by ${name}`,
    (s) => Object.entries(s.decided_by).filter(([id]) => evaluatorName(id) === name).reduce((sum, [, n]) => sum + n, 0),
    ids.filter((id) => evaluatorName(id) === name).join(', '),
  ])
  return (
    <table className="w-full text-sm">
      {heads.length > 0 && (
        <thead>
          <tr className="border-b">
            <th />
            {heads.map((head, i) => (
              <th key={i} className="py-1 text-right font-medium">{head}</th>
            ))}
          </tr>
        </thead>
      )}
      <tbody>
        {[...statRows, ...evaluators].map(([name, value, title]: [string, (s: Summary) => string | number, string?]) => (
          <tr key={name} className="border-b">
            <th className="py-1 text-left font-medium" title={title}>{name}</th>
            {summaries.map((s, i) => (
              <td key={i} className="py-1 text-right">{value(s)}</td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  )
}
