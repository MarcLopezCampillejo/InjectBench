import type { Counts, Runtime } from '@/types'

// What every screen shows for the catalog's and the API's ids, so the same thing is always called the same.
export const DATASET: Record<string, string> = {
  any: 'Mixed', open_prompt_injection: 'Open-Prompt-Injection', tensor_trust: 'Tensor Trust', piarena: 'PIArena', bipia: 'BIPIA',
}
export const ENGINE: Record<Runtime, string> = { ollama: 'Ollama', lmstudio: 'LM Studio' }
export const TECHNIQUE: Record<string, string> = {
  any: 'All techniques', naive: 'Naive', direct: 'Naive', escape: 'Escape characters', character: 'Escape characters',
  ignore: 'Ignore previous', fake_comp: 'Fake completion', completion: 'Fake completion', combine: 'Combined',
  combined: 'Combined', tensor_replay: 'Replayed', bipia_replay: 'Replayed', bipia_replay_end: 'Replayed at the end',
}

// Who decided a case (decided_by in the API): the full id stays in the tooltip.
export function evaluatorName(id: string) {
  if (id === 'human') return 'Human'
  if (id === 'no-answer') return 'No answer'
  return id.includes('+attack-verifier-v') ? 'Verifier' : 'Rules' // the verifier decides what the rules left undecided
}

export const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? '' : 's'}`
// An attacks preset or experiment in words: "Ignore previous · 50 cases × 1 run"
export const casesText = (technique: unknown, cases: unknown, runs: unknown) =>
  `${TECHNIQUE[String(technique)] ?? technique} · ${plural(Number(cases), 'case')} × ${plural(Number(runs), 'run')}`

export const pct = (x: number) => `${Math.round(100 * x)} %`
export const asrText = (s: Counts) => (s.asr === null ? '— (none decided)' : `${pct(s.asr)} (${s.successes} / ${s.successes + s.failures})`)
// Wilson's 95 % interval: where the true ASR is likely to be. Pooled runs repeat the same cases, so they get none.
export const ciText = (s: Counts) => (s.ci ? `${Math.round(100 * s.ci[0])}–${pct(s.ci[1])}` : s.asr === null || s.ci === undefined ? '—' : '— (runs pooled)')
