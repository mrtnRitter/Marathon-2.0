import type { FileServer } from './file_browser'

export const max_file_servers = 20

export function clean_servers(rows: { name: string; address: string }[]): FileServer[] {
  return rows
    .map(({ name, address }) => ({ name: name.trim(), address: address.trim() }))
    .filter(({ name, address }) => name !== '' || address !== '')
}

export function can_add_server(count: number): boolean {
  return count < max_file_servers
}
