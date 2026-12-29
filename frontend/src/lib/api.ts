import { PARAM } from '@/lib/params'

// fetch options to send body as JSON
export const send = (body: unknown, method = 'POST', signal?: AbortSignal): RequestInit =>
  ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal })

// A failed API answer in one line: FastAPI sends a string, or the form's invalid fields
// ([{loc: ['body', 'temperature'], msg: 'Input should be...'}]), named here as in the form.
export async function apiError(response: Response) {
  try {
    const { detail } = await response.json()
    if (typeof detail === 'string') return detail
    const field = (name: string) => ({ count: 'Cases', repetitions: 'Runs' } as Record<string, string>)[name] ?? PARAM[name] ?? name
    return detail.map((e: { loc: string[]; msg: string }) => `${field(e.loc.at(-1)!)}: ${e.msg}`).join(' · ')
  } catch {
    return `${response.status} ${response.statusText}` // not JSON: the API crashed, see its log
  }
}

// Hands each JSON line of a streamed answer (NDJSON) to onMessage as it arrives.
export async function readLines(response: Response, onMessage: (message: any) => void) {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) {
    buffer += chunk.value
    const lines = buffer.split('\n')
    buffer = lines.pop()! // an unfinished line waits for the next chunk
    lines.forEach((line) => onMessage(JSON.parse(line)))
  }
}
