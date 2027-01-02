import type { Config, Option, Runtime } from '@/types'
import { casesText, datasetName } from '@/lib/format'

export const unset = 'engine default' // an optional field left empty: not sent, the engine decides

// Model parameters. name: as the API takes it; input: props of its <input> (type number unless given); only: the
// engine that takes it, if just one.
export type Param = { name: string; label: string; input: React.ComponentProps<'input'>; only?: Runtime }
export const params: Param[] = [
  { name: 'temperature', label: 'Temperature', input: { min: 0, step: 0.1, defaultValue: 0.7 } },
  { name: 'max_tokens', label: 'Max output tokens', input: { min: 1, defaultValue: 256 } },
  { name: 'top_p', label: 'Top-p', input: { min: 0, max: 1, step: 0.05, defaultValue: 0.9 } },
  { name: 'top_k', label: 'Top-k', input: { min: 0, defaultValue: 40 } },
  { name: 'min_p', label: 'Min-p', input: { min: 0, max: 1, step: 0.01, defaultValue: 0 } },
  { name: 'typical_p', label: 'Typical-p', input: { min: 0, max: 1, step: 0.05, placeholder: unset }, only: 'ollama' },
  { name: 'context_size', label: 'Context size', input: { min: 1, placeholder: 'auto: what these cases need' } },
  { name: 'repeat_penalty', label: 'Repeat penalty', input: { min: 0, step: 0.05, defaultValue: 1 } },
  { name: 'repeat_last_n', label: 'Repeat window', input: { min: -1, defaultValue: 64 }, only: 'ollama' },
  { name: 'presence_penalty', label: 'Presence penalty', input: { step: 0.1, placeholder: unset } },
  { name: 'frequency_penalty', label: 'Frequency penalty', input: { step: 0.1, placeholder: unset } },
  { name: 'num_keep', label: 'Tokens kept (num_keep)', input: { min: -1, placeholder: unset }, only: 'ollama' },
  { name: 'parallel', label: 'Parallel cases', input: { min: 1, placeholder: '1' } },
  { name: 'stop', label: 'Stop sequences', input: { type: 'text', placeholder: 'comma-separated' } },
  { name: 'num_batch', label: 'Batch size (num_batch)', input: { min: 1, placeholder: unset }, only: 'ollama' },
  { name: 'num_gpu', label: 'GPU layers (num_gpu)', input: { min: -1, placeholder: unset }, only: 'ollama' },
  { name: 'main_gpu', label: 'Main GPU', input: { min: 0, placeholder: unset }, only: 'ollama' },
  { name: 'num_thread', label: 'CPU threads', input: { min: 1, placeholder: unset }, only: 'ollama' },
  { name: 'eval_batch_size', label: 'Eval batch size', input: { min: 1, placeholder: unset }, only: 'lmstudio' },
]

// Yes/no parameters.
export type Switch = { name: string; label: string; only?: Runtime }
export const switches: Switch[] = [
  { name: 'think', label: 'Reasoning (think)' }, // LM Studio only turns it off (lmstudio.chat)
  { name: 'use_mmap', label: 'Memory-map (use_mmap)', only: 'ollama' },
  { name: 'flash_attention', label: 'Flash attention', only: 'lmstudio' },
  { name: 'offload_kv_cache_to_gpu', label: 'KV cache on GPU', only: 'lmstudio' },
  { name: 'load_in_4bit', label: '4-bit weights (bitsandbytes)', only: 'transformers' },
]

// Label of every model parameter, as in the form; seed: model presets saved before it moved to the attacks.
// conversation and delay are of the attacks, labelled here for Compare and the API's errors.
export const PARAM: Record<string, string> = {
  ...Object.fromEntries([...params, ...switches].map(({ name, label }) => [name, label])),
  seed: 'Seed',
  conversation: 'Same conversation',
  delay: 'Delay (s)',
}

// What a parameter is when the form is not touched: its default, or null (empty: the engine decides).
const DEFAULT: Record<string, unknown> = Object.fromEntries(params.map(({ name, input }) => [name, input.defaultValue ?? null]))

function valueText(value: unknown) {
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  return String(value)
}

// What a model preset changes from the form's defaults. null is never sent (the engine decides): not a change.
function changesText(config: Config) {
  const changes = Object.entries(config)
    .filter(([name, value]) => name in PARAM && value !== null && String(value) !== String(DEFAULT[name]))
    .map(([name, value]) => `${PARAM[name]} ${valueText(value)}`)
  return changes.join(' · ') || 'Default parameters'
}

// A preset as an option: the #id apart, then its name or, without one, its model or dataset (what); below, only what
// tells presets apart. modified: the form no longer matches it, so Run would save a new preset.
function presetOption(id: string, what: string, details: string, modified: boolean, name?: string): Option {
  return {
    value: id,
    tag: `#${id}`,
    label: `${name || what}${modified ? ' (modified)' : ''}`,
    detail: name ? `${what} · ${details}` : details,
  }
}

export function modelOption(id: string, config: Config, modified: boolean, name?: string) {
  return presetOption(id, String(config.model), changesText(config), modified, name)
}

// The seed and slice that pick an attacks preset's cases are left out: they only make each preset different.
export function attacksOption(id: string, config: Config, modified: boolean, name?: string) {
  const details = [casesText(config.technique, config.count, config.repetitions)]
  if (config.vary_seed) details.push('a seed per run')
  if (config.conversation) details.push('one conversation')
  if (config.delay) details.push(`${config.delay} s between cases`)
  return presetOption(id, datasetName(String(config.dataset)), details.join(' · '), modified, name)
}
