import {
  Select, SelectContent, SelectGroup, SelectItem, SelectLabel, SelectTrigger, SelectValue,
} from '@/components/ui/select'
import type { Option } from '@/types'

// A dropdown of options: grouped under their group, with the muted tag (#id) before the label and the detail below.
export function Choice({ id, options, ...props }: { id: string; options: Option[] } & React.ComponentProps<typeof Select>) {
  const tagged = (o: Option) => (
    <>
      {o.tag && <span className="mr-2 inline-block min-w-7 text-muted-foreground tabular-nums">{o.tag}</span>}
      {o.label}
    </>
  )
  return (
    <Select items={options} {...props}>
      <SelectTrigger id={id} className="w-full min-w-0">
        {/* min-w-0 here and on the trigger: flex and grid items are never narrower than their text, so a long label would overflow instead of truncating */}
        <SelectValue className="min-w-0">
          {(value: string | null) => {
            const picked = options.find((o) => o.value === value)
            return picked && <span className="truncate">{tagged(picked)}</span>
          }}
        </SelectValue>
      </SelectTrigger>
      <SelectContent>
        {[...new Set(options.map((o) => o.group))].map((group) => (
          <SelectGroup key={group ?? ''}>
            {group && <SelectLabel>{group}</SelectLabel>}
            {options.filter((o) => o.group === group).map((o) => (
              <SelectItem key={o.value} value={o.value} className={options.some((x) => x.detail) ? 'border-b py-2 last:border-b-0' : undefined}>
                <span className="whitespace-normal">
                  <span className={o.detail ? 'font-medium' : ''}>{tagged(o)}</span>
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
