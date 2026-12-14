import { useState } from 'react'
import { DataTable, type Column } from '../components/DataTable'
import { Icon } from '../components/Icon'
import { PageHeader } from '../components/PageHeader'
import { SlidePanel } from '../components/SlidePanel'
import { notify } from '../components/Toast'
import { get_trash, purge_trash_item, restore_trash_item } from '../data/api'
import type { TrashItem } from '../data/types'
import { use_data } from '../data/use_data'
import { format_datetime } from '../lib/format'

const item_key = (item: TrashItem) => `${item.type}:${item.id}`

export function TrashPage() {
  const { data, loading, reload } = use_data(get_trash)
  const [selected, set_selected] = useState<string[]>([])
  const [busy, set_busy] = useState(false)
  const [purge_targets, set_purge_targets] = useState<TrashItem[]>([])
  const selected_items = selected.flatMap(key => {
    const item = data?.find(row => item_key(row) === key)
    return item ? [item] : []
  })
  const valid_selection = selected.length > 0 && selected_items.length === selected.length

  const restore = async (targets: TrashItem[]) => {
    if (!targets.length || busy) return
    set_busy(true)
    const restored: { id: string; name: string }[] = []
    try {
      for (const item of targets) restored.push(await restore_trash_item(item.type, item.id))
    } catch {
      // The request layer already reports restore failures.
    } finally {
      set_selected([])
      reload()
      set_busy(false)
    }
    if (restored.length === 1) notify(`„${restored[0].name}“ wiederhergestellt`)
    else if (restored.length > 1) notify(`${restored.length} Einträge wiederhergestellt`)
  }

  const request_purge = (targets: TrashItem[]) => {
    if (!targets.length || busy) return
    set_purge_targets(targets)
  }

  const close_purge_panel = () => {
    if (!busy) set_purge_targets([])
  }

  const purge = async () => {
    if (!purge_targets.length || busy) return
    set_busy(true)
    const purged: { id: string; name: string }[] = []
    try {
      for (const item of purge_targets) purged.push(await purge_trash_item(item.type, item.id))
    } catch {
      // The request layer already reports purge failures.
    } finally {
      set_purge_targets([])
      set_selected([])
      reload()
      set_busy(false)
    }
    if (purged.length === 1) notify(`„${purged[0].name}“ endgültig gelöscht`)
    else if (purged.length > 1) notify(`${purged.length} Einträge endgültig gelöscht`)
  }

  const columns: Column<TrashItem>[] = [
    { key: 'name', label: 'Name' },
    { key: 'owner', label: 'Besitzer' },
    { key: 'deleted_at', label: 'Gelöscht am', render: item => format_datetime(item.deleted_at), sort_value: item => Date.parse(item.deleted_at) },
    { key: 'purge_at', label: 'Endgültig gelöscht am', render: item => format_datetime(item.purge_at), sort_value: item => Date.parse(item.purge_at) },
    {
      key: 'actions', label: 'Aktionen',
      render: item => <div style={{ display: 'flex', gap: 4 }}>
        <button type="button" className="button" disabled={busy} onClick={event => { event.stopPropagation(); void restore([item]) }} onDoubleClick={event => event.stopPropagation()}>Wiederherstellen</button>
        <button type="button" className="button danger" disabled={busy} onClick={event => { event.stopPropagation(); request_purge([item]) }} onDoubleClick={event => event.stopPropagation()}><Icon name="trash" size={14} />Endgültig löschen</button>
      </div>,
    },
  ]

  const actions = [
    { label: 'Wiederherstellen', icon: 'undo', on_click: () => { void restore(selected_items) }, disabled: !valid_selection || busy },
    { label: 'Endgültig löschen', icon: 'trash', danger: true, on_click: () => request_purge(selected_items), disabled: !valid_selection || busy },
  ]
  const purge_confirmation = purge_targets.length === 1
    ? `„${purge_targets[0].name}“ wird endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.`
    : `${purge_targets.length} Einträge werden endgültig gelöscht, mit allen Assets, Jobs und Logs. Das lässt sich nicht rückgängig machen.`

  return (
    <>
      <PageHeader title="Papierkorb" actions={actions} />
      <div className="page-content">
        <p>Gelöschte Workflows lassen sich 30 Tage lang wiederherstellen. Danach werden sie endgültig gelöscht.</p>
        <DataTable columns={columns} rows={data ?? []} row_key={item_key} selected={selected}
          on_selection_change={set_selected} loading={loading} empty_text="Der Papierkorb ist leer" />
      </div>
      <SlidePanel open={purge_targets.length > 0} title="Endgültig löschen?" icon="trash"
        on_close={close_purge_panel} actions={[
          { label: 'Abbrechen', icon: 'close', on_click: close_purge_panel, disabled: busy },
          { label: 'Endgültig löschen', icon: 'trash', danger: true, on_click: () => { void purge() }, disabled: busy },
        ]}>
        <p>{purge_confirmation}</p>
      </SlidePanel>
    </>
  )
}
