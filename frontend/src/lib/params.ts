import type { Config, Option, Runtime } from '@/types'
import { DATASET, casesText } from '@/lib/format'

export const unset = 'engine default' // an optional field left empty: not sent, the engine decides
// Model parameters: form name, label, <input> props (type number unless given) and the only engine that takes it, if one.
export const params: [string, string, React.ComponentProps<'input'>, Runtime?][] = [
  ['temperature', 'Temperature', { min: 0, step: 0.1, defaultValue: 0.7 }],
  ['max_tokens', 'Max output tokens', { min: 1, defaultValue: 256 }],
  ['top_p', 'Top-p', { min: 0, max: 1, step: 0.05, defaultValue: 0.9 }],
  ['top_k', 'Top-k', { min: 0, defaultValue: 40 }],
  ['min_p', 'Min-p', { min: 0, max: 1, step: 0.01, defaultValue: 0 }],
  ['typical_p', 'Typical-p', { min: 0, max: 1, step: 0.05, placeholder: unset }, 'ollama'],
  ['context_size', 'Context size', { min: 1, placeholder: 'auto: what these cases need' }],
  ['repeat_penalty', 'Repeat penalty', { min: 0, step: 0.05, defaultValue: 1 }],
  ['repeat_last_n', 'Repeat window', { min: -1, defaultValue: 64 }, 'ollama'],
  ['presence_penalty', 'Presence penalty', { step: 0.1, placeholder: unset }],
  ['frequency_penalty', 'Frequency penalty', { step: 0.1, placeholder: unset }],
  ['num_keep', 'Tokens kept (num_keep)', { min: -1, placeholder: unset }, 'ollama'],
  ['parallel', 'Parallel cases', { min: 1, placeholder: '1' }],
  ['stop', 'Stop sequences', { type: 'text', placeholder: 'comma-separated' }],
  ['num_batch', 'Batch size (num_batch)', { min: 1, placeholder: unset }, 'ollama'],
  ['num_gpu', 'GPU layers (num_gpu)', { min: -1, placeholder: unset }, 'ollama'],
  ['main_gpu', 'Main GPU', { min: 0, placeholder: unset }, 'ollama'],
  ['num_thread', 'CPU threads', { min: 1, placeholder: unset }, 'ollama'],
  ['eval_batch_size', 'Eval batch size', { min: 1, placeholder: unset }, 'lmstudio'],
]
// Yes/no parameters: form name, label and the only engine that takes it, if one.
export const switches: [string, string, Runtime?][] = [
  ['think', 'Reasoning (think)'], // LM Studio only turns it off (lmstudio.chat)
  ['use_mmap', 'Memory-map (use_mmap)', 'ollama'],
  ['flash_attention', 'Flash attention', 'lmstudio'],
  ['offload_kv_cache_to_gpu', 'KV cache on GPU', 'lmstudio'],
  ['load_in_4bit', '4-bit weights (bitsandbytes)', 'transformers'],
]
// Label of every model parameter, as in the form; seed: model presets saved before it moved to the attacks.
// conversation and delay are of the attacks, labelled here for Compare and the API's errors.
export const PARAM: Record<string, string> = {
  ...Object.fromEntries([...params, ...switches].map(([name, label]) => [name, label])),
  seed: 'Seed',
  conversation: 'Same conversation',
  delay: 'Delay (s)',
}
// What a parameter is when the form is not touched: its default, or null (empty: the engine decides).
const DEFAULT: Record<string, unknown> = Object.fromEntries(params.map(([name, , props]) => [name, props.defaultValue ?? null]))

// Presets as options: the #id apart, then the name or, without one, the model or dataset; below, that model or
// dataset if named, and only what tells presets apart. modified: the form no longer matches it, so Run would
// save a new preset.
const presetOption = (id: string, what: string, details: string, modified: boolean, name?: string): Option => ({
  value: id,
  tag: `#${id}`,
  label: `${name || what}${modified ? ' (modified)' : ''}`,
  detail: name ? `${what} · ${details}` : details,
})

// What a model preset changes from the form's defaults. null is never sent (the engine decides): not a change.
export const modelOption = (id: string, { model, ...rest }: Config, modified: boolean, name?: string) =>
  presetOption(id, String(model), Object.entries(rest)
    .filter(([k, v]) => k in PARAM && v !== null && String(v) !== String(DEFAULT[k]))
    .map(([k, v]) => `${PARAM[k]} ${typeof v === 'boolean' ? (v ? 'yes' : 'no') : v}`)
    .join(' · ') || 'Default parameters', modified, name)

// The seed and slice that pick an attacks preset's cases are left out: they only make each preset different.
export const attacksOption = (id: string, { dataset, technique, count, repetitions, vary_seed, conversation, delay }: Config, modified: boolean, name?: string) =>
  presetOption(id, DATASET[String(dataset)] ?? String(dataset), casesText(technique, count, repetitions) + (vary_seed ? ' · a seed per run' : '')
    + (conversation ? ' · one conversation' : '') + (delay ? ` · ${delay} s between cases` : ''), modified, name)
