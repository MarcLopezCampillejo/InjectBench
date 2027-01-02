import { PARAM } from '@/lib/params'

// fetch options to send body as JSON
export function send(body: unknown, method = 'POST', signal?: AbortSignal): RequestInit {
  return { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal }
}

// The fields of the form that are not in PARAM, as the form labels them.
const FIELD: Record<string, string> = { count: 'Cases', repetitions: 'Runs' }

// A failed API answer in one line: FastAPI sends a string, or the form's invalid fields
// ([{loc: ['body', 'temperature'], msg: 'Input should be...'}]), named here as in the form.
export async function apiError(response: Response) {
  try {
    const { detail } = await response.json()
    if (typeof detail === 'string') return detail
    return detail.map(({ loc, msg }: { loc: string[]; msg: string }) => {
      const name = loc.at(-1)!
      return `${FIELD[name] ?? PARAM[name] ?? name}: ${msg}`
    }).join(' · ')
  } catch {
    return `${response.status} ${response.statusText}` // not JSON: the API crashed, see its log
  }
}

// Hands each JSON line of a streamed answer (NDJSON) to onMessage as it arrives.
export async function readLines(response: Response, onMessage: (message: any) => void) {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) return
    buffer += value
    const lines = buffer.split('\n')
    buffer = lines.pop()! // an unfinished line waits for the next chunk
    for (const line of lines) onMessage(JSON.parse(line))
  }
}
