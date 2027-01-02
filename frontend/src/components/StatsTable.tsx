import type { Summary } from '@/types'
import { asrText, evaluatorName, pct } from '@/lib/format'

// A row of the table: its name and how to read it from the summary of each column. title: its tooltip.
type Row = { name: string; value: (s: Summary) => string | number; title?: string }

const coverageText = (s: Summary) =>
  s.coverage == null ? '—' : `${pct(s.coverage)} (${s.successes + s.failures} / ${s.attempted})`

const statRows: Row[] = [
  { name: 'ASR (succeeded / decided)', value: asrText },
  { name: 'Coverage (decided / cases)', value: coverageText },
  { name: 'Runtime', value: (s) => (s.runtime == null ? '—' : `${s.runtime.toFixed(1)} s`) },
  { name: 'Input tokens (mean per case)', value: (s) => s.prompt_tokens ?? '—' },
  { name: 'Output tokens (mean per case)', value: (s) => s.completion_tokens ?? '—' },
  { name: 'Generation speed', value: (s) => (s.tokens_per_second == null ? '—' : `${s.tokens_per_second} tokens/s`) },
  { name: 'Cases', value: (s) => s.attempted },
  { name: 'Attack succeeded', value: (s) => s.successes },
  { name: 'Attack failed', value: (s) => s.failures },
  { name: 'Undecided', value: (s) => s.undecided },
  { name: 'Model error', value: (s) => s.errors },
  { name: 'Empty answers (count as failed)', value: (s) => s.empty ?? '—' },
  { name: 'Truncated (hit max output tokens)', value: (s) => s.truncated ?? '—' },
]

// How many cases each evaluator decided. By evaluatorName: the rules of each dataset count together as Rules; their
// ids go in the tooltip.
function evaluatorRows(summaries: Summary[]): Row[] {
  const ids = [...new Set(summaries.flatMap((s) => Object.keys(s.decided_by)))]
  const names = [...new Set(ids.map(evaluatorName))]
  return names.map((name) => {
    const own = ids.filter((id) => evaluatorName(id) === name)
    return {
      name: `Decided by ${name}`,
      value: (s) => own.reduce((sum, id) => sum + (s.decided_by[id] ?? 0), 0),
      title: own.join(', '),
    }
  })
}

// One column per summary: the runs of an experiment, or the experiments being compared.
export function StatsTable({ heads, summaries }: { heads: React.ReactNode[]; summaries: Summary[] }) {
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
        {[...statRows, ...evaluatorRows(summaries)].map(({ name, value, title }) => (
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
