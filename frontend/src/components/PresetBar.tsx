import { useState } from 'react'
import { Combobox } from '@base-ui/react/combobox'
import { CheckIcon, ChevronDownIcon, SearchIcon } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { CardAction } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { Option } from '@/types'

// A card's preset: the one its fields start from, and Save to keep the fields as they are now, with a name.
// saved: the preset's name, where the name field starts.
export function PresetBar({ id, options, value, onPick, saved, onSave }: {
  id: string
  options: Option[]
  value: string
  onPick: (id: string) => void
  saved: string
  onSave: (name: string) => void
}) {
  const [name, setName] = useState(saved)
  return (
    <CardAction className="flex w-[36rem] items-center gap-2">
      <Label htmlFor={id} className="text-muted-foreground">Preset</Label>
      <PresetSearch id={id} options={options} value={value} onPick={onPick} />
      {/* No name attribute: not sent with the form. stopPropagation: typing a name does not warm up the model. */}
      <Input
        aria-label="Preset name"
        placeholder="Name (optional)"
        className="w-36"
        value={name}
        onChange={(e) => {
          e.stopPropagation()
          setName(e.target.value)
        }}
        onKeyDown={(e) => {
          if (e.key !== 'Enter') return
          e.preventDefault() // Enter saves the preset instead of running the attack
          onSave(name)
        }}
      />
      <Button type="button" variant="outline" onClick={() => onSave(name)}>Save</Button>
    </CardAction>
  )
}

// The presets of a card, searched by #id or name (also by what they set: model or dataset, parameters).
function PresetSearch({ id, options, value, onPick }: {
  id: string
  options: Option[]
  value: string
  onPick: (id: string) => void
}) {
  const byId = Object.fromEntries(options.map((o) => [o.value, o]))
  const picked = byId[value]

  function matches(presetId: string, query: string) {
    const { tag, label, detail } = byId[presetId]
    return [tag, label, detail].join(' ').toLowerCase().includes(query.trim().toLowerCase())
  }

  // New (no #id) leaves the field empty, its name as the placeholder: nothing to delete before searching.
  function fieldText(presetId: string) {
    const preset = byId[presetId]
    return preset?.tag ? `${preset.tag} ${preset.label}` : ''
  }

  // Items and value are the ids, not the options: the page re-renders every second (the queue's poll) with new
  // option objects, and a new selected object made the combobox rewrite the field, wiping what was typed.
  return (
    <Combobox.Root
      items={options.map((o) => o.value)}
      value={value}
      onValueChange={(presetId) => presetId && onPick(presetId)}
      itemToStringLabel={fieldText}
      filter={matches}
    >
      <div className="relative min-w-0 flex-1">
        <SearchIcon className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-muted-foreground" />
        {/* No name: not sent with the form. stopPropagation: searching does not warm up the model; preventDefault:
            Enter picks the highlighted preset, never submits the form (that would run it). */}
        <Combobox.Input
          id={id}
          placeholder={picked && !picked.tag ? picked.label : 'Search #id or name'}
          render={<Input className="pr-8 pl-8" />}
          onFocus={(e) => e.currentTarget.select()} // a chosen preset's text is replaced by typing, not added to
          onChange={(e) => e.stopPropagation()}
          onKeyDown={(e) => e.key === 'Enter' && e.preventDefault()}
        />
        <Combobox.Trigger aria-label="Show presets" className="absolute top-1/2 right-2 -translate-y-1/2 text-muted-foreground">
          <ChevronDownIcon className="size-4" />
        </Combobox.Trigger>
      </div>
      <Combobox.Portal>
        <Combobox.Positioner sideOffset={4} className="isolate z-50">
          <Combobox.Popup className="max-h-(--available-height) w-(--anchor-width) overflow-y-auto rounded-lg bg-popover p-1 text-popover-foreground shadow-md ring-1 ring-foreground/10">
            <Combobox.Empty className="px-2 py-1.5 text-sm text-muted-foreground empty:hidden">No preset matches</Combobox.Empty>
            <Combobox.List>
              {(presetId: string) => byId[presetId] && <PresetItem key={presetId} preset={byId[presetId]} />}
            </Combobox.List>
          </Combobox.Popup>
        </Combobox.Positioner>
      </Combobox.Portal>
    </Combobox.Root>
  )
}

function PresetItem({ preset }: { preset: Option }) {
  return (
    <Combobox.Item
      value={preset.value}
      className="relative cursor-default rounded-md border-b py-2 pr-8 pl-1.5 text-sm outline-hidden select-none last:border-b-0 data-highlighted:bg-accent data-highlighted:text-accent-foreground"
    >
      <span className="font-medium">
        {preset.tag && <span className="mr-2 inline-block min-w-7 text-muted-foreground tabular-nums">{preset.tag}</span>}
        {preset.label}
      </span>
      {preset.detail && <span className="block text-xs text-muted-foreground">{preset.detail}</span>}
      <Combobox.ItemIndicator className="absolute top-1/2 right-2 -translate-y-1/2">
        <CheckIcon className="size-4" />
      </Combobox.ItemIndicator>
    </Combobox.Item>
  )
}
