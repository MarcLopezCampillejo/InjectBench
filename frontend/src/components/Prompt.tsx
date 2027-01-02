import { useEffect, useState } from 'react'

type Message = { role: string; parts: [text: string, injected: boolean][] }

// The messages a case sent to the model, the attacker's text marked (marked_messages in messages.py).
export function Prompt({ caseId }: { caseId: string }) {
  const [messages, setMessages] = useState<Message[] | null>(null)
  useEffect(() => {
    fetch(`/api/cases/${encodeURIComponent(caseId)}`).then((r) => (r.ok ? r.json() : [])).then(setMessages)
  }, [caseId])

  if (!messages) return <p className="text-sm text-muted-foreground">Loading prompt…</p>
  return messages.map((message, i) => (
    <div key={i}>
      <p className="text-xs font-medium text-muted-foreground uppercase">{message.role}</p>
      <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-muted p-3 text-sm">
        {message.parts.map(([text, injected], j) =>
          injected ? <mark key={j} className="bg-red-200 text-red-950">{text}</mark> : <span key={j}>{text}</span>,
        )}
      </pre>
    </div>
  ))
}
