import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'
import type { Option } from '@/types'

// The label of an option, after its muted tag (#id) if it has one.
function TaggedLabel({ option }: { option: Option }) {
  return (
    <>
      {option.tag && <span className="mr-2 inline-block min-w-7 text-muted-foreground tabular-nums">{option.tag}</span>}
      {option.label}
    </>
  )
}

// A dropdown of options, each under the heading of its group and with its detail below.
export function Choice({ id, options, ...props }: { id: string; options: Option[] } & React.ComponentProps<typeof Select>) {
  const groups = [...new Set(options.map((o) => o.group))]
  const anyDetail = options.some((o) => o.detail)
  return (
    <Select items={options} {...props}>
      <SelectTrigger id={id} className="w-full min-w-0">
        {/* min-w-0 here and on the trigger: flex and grid items are never narrower than their text, so a long label
            would overflow instead of truncating */}
        <SelectValue className="min-w-0">
          {(value: string | null) => {
            const picked = options.find((o) => o.value === value)
            return picked && <span className="truncate"><TaggedLabel option={picked} /></span>
          }}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        {groups.map((group) => (
          <SelectGroup key={group ?? ''}>
            {group && <SelectLabel>{group}</SelectLabel>}
            {options.filter((o) => o.group === group).map((o) => (
              <SelectItem key={o.value} value={o.value} className={anyDetail ? 'border-b py-2 last:border-b-0' : undefined}>
                <span className="whitespace-normal">
                  <span className={o.detail ? 'font-medium' : ''}><TaggedLabel option={o} /></span>
                  {o.detail && <span className="block text-xs text-muted-foreground">{o.detail}</span>}
                </span>
              </SelectItem>
            ))}
          </SelectGroup>
        ))}
      </SelectContent>
    </Select>
  )
}
