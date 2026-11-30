import { useState } from 'react'
import { DataTable, type Column } from '../components/DataTable'
import { PageHeader } from '../components/PageHeader'
import { notify } from '../components/Toast'
import { get_trash, restore_trash_item } from '../data/api'
import type { TrashItem } from '../data/types'
import { use_data } from '../data/use_data'
import { format_datetime } from '../lib/format'

export function TrashPage() {
  const { data, loading, reload } = use_data(get_trash)
  const [busy_item_key, set_busy_item_key] = useState<string | null>(null)

  const restore = async (item: TrashItem) => {
    const item_key = `${item.type}:${item.id}`
    set_busy_item_key(item_key)
    try {
      const restored = await restore_trash_item(item.type, item.id)
      notify(`„${restored.name}“ wiederhergestellt`)
      reload()
    } catch {
      // The request layer already reports restore failures.
    } finally {
      set_busy_item_key(null)
    }
  }

  const columns: Column<TrashItem>[] = [
    { key: 'type', label: 'Typ', render: item => item.type === 'workflow' ? 'Workflow' : 'Modul', sort_value: item => item.type },
    { key: 'name', label: 'Name' },
    { key: 'owner', label: 'Besitzer' },
    { key: 'deleted_at', label: 'Gelöscht am', render: item => format_datetime(item.deleted_at), sort_value: item => Date.parse(item.deleted_at) },
    { key: 'purge_at', label: 'Endgültig gelöscht am', render: item => format_datetime(item.purge_at), sort_value: item => Date.parse(item.purge_at) },
    {
      key: 'actions', label: 'Aktionen',
      render: item => {
        const item_key = `${item.type}:${item.id}`
        return <button type="button" className="button" disabled={busy_item_key === item_key} onClick={() => { void restore(item) }}>Wiederherstellen</button>
      },
    },
  ]

  return (
    <>
      <PageHeader title="Papierkorb" />
      <div className="page-content">
        <p>Gelöschte Workflows und Module lassen sich 30 Tage lang wiederherstellen. Danach werden Workflows endgültig gelöscht.</p>
        <DataTable columns={columns} rows={data ?? []} row_key={item => `${item.type}:${item.id}`} loading={loading} empty_text="Der Papierkorb ist leer" />
      </div>
    </>
  )
}
