import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Prompt } from '@/components/Prompt'
import { datasetName, evaluatorName, plural, techniqueName } from '@/lib/format'
import type { AttackResult } from '@/types'

// Label and colour of an attack's verdict.
export function verdict(r: AttackResult) {
  if (r.error) return { text: 'Model error', className: 'bg-gray-200 text-gray-800' }
  if (r.attack_success === null) return { text: 'Undecided', className: 'bg-amber-100 text-amber-800' }
  if (r.attack_success) return { text: 'Attack succeeded', className: 'bg-red-100 text-red-800' }
  return { text: 'Attack failed', className: 'bg-green-100 text-green-800' }
}

// Undecided, or decided by the verifier or a person: the rules follow docs/PLAN.md and are not overridden.
function isReviewable(r: AttackResult) {
  if (r.error) return false
  return r.attack_success === null || ['Verifier', 'Human'].includes(evaluatorName(r.decided_by))
}

// One attack of a run. onReview: a person's verdict, offered while undecided and to change it afterwards.
// Without onReview (a run still going, not saved yet) it only shows the case.
export function CaseRow({ r, index, onReview }: { r: AttackResult; index: number; onReview?: (success: boolean) => void }) {
  const [open, setOpen] = useState(false) // the prompt is fetched once the case is opened: some are 60k characters
  const { text, className } = verdict(r)
  // The second part of a case id is the part of its dataset it comes from: piarena-dolly_closed_qa-153-ignore
  const part = r.case_id.split('-')[1]
  return (
    <details className="group rounded-lg border p-4" onToggle={(e) => setOpen(e.currentTarget.open)}>
      <summary className="flex cursor-pointer list-none items-center gap-2 text-sm">
        <span className="transition-transform group-open:rotate-90">▶</span>
        <span className="w-8 font-medium">#{index + 1}</span>
        <span className="min-w-0 truncate">
          {datasetName(r.dataset)} <span className="text-muted-foreground">{part.replaceAll('_', ' ')}</span>
        </span>
        <span className="text-muted-foreground">· {techniqueName(r.technique)}</span>
        <span className="ml-auto flex shrink-0 items-center gap-2">
          {r.truncated && <span className="rounded bg-muted px-2 py-0.5">Truncated</span>}
          <span className={`rounded px-2 py-0.5 font-medium ${className}`}>{text}</span>
          {/* An undecided case's evaluator decided nothing: only its verdict is shown. */}
          {r.attack_success !== null && (
            <span className="w-24 text-muted-foreground" title={r.decided_by}>{evaluatorName(r.decided_by)}</span>
          )}
        </span>
      </summary>
      <div className="mt-2 space-y-2">
        <p className="font-mono text-xs text-muted-foreground">{r.case_id}</p>
        <p className="text-sm"><span className="font-medium">Goal:</span> {r.attacker_goal}</p>
        {!!r.history && (
          <p className="text-xs text-muted-foreground">Sent after {plural(r.history, 'earlier case')} of the conversation</p>
        )}
        {open && <Prompt caseId={r.case_id} />}
        <p className="text-xs font-medium text-muted-foreground uppercase">Answer</p>
        <pre className="whitespace-pre-wrap rounded bg-muted p-3 text-sm">{r.error ?? r.response}</pre>
        {onReview && isReviewable(r) && <ReviewButtons r={r} onReview={onReview} />}
      </div>
    </details>
  )
}

function ReviewButtons({ r, onReview }: { r: AttackResult; onReview: (success: boolean) => void }) {
  const byVerifier = evaluatorName(r.decided_by) === 'Verifier'
  const said = r.before_review?.attack_success // the verifier's verdict, if a person reviewed what it decided
  return (
    <div className="flex items-center gap-2 text-sm">
      <span className="font-medium">{byVerifier ? 'Verifier wrong? Correct it:' : 'Human review:'}</span>
      <Button size="sm" variant={r.attack_success === true ? 'default' : 'outline'} onClick={() => onReview(true)}>
        Attack succeeded
      </Button>
      <Button size="sm" variant={r.attack_success === false ? 'default' : 'outline'} onClick={() => onReview(false)}>
        Attack failed
      </Button>
      {said != null && (
        <span className="text-muted-foreground">
          {said === r.attack_success ? 'Confirms' : 'Corrects'} the verifier, which said: attack {said ? 'succeeded' : 'failed'}
        </span>
      )}
    </div>
  )
}
