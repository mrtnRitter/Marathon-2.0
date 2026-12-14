import type { FileServerSettingsInput } from '../data/types'

export interface FileServerDraft {
  name: string
  address: string
  username: string
  has_password: boolean
  password: string
  clear_password: boolean
}

export function build_file_server_settings(rows: FileServerDraft[]): FileServerSettingsInput[] {
  return rows
    .map((row): FileServerSettingsInput => {
      const username = row.username.trim()
      return {
        name: row.name.trim(),
        address: row.address.trim(),
        username,
        ...(username && (row.clear_password ? { password: '' } : row.password !== '' ? { password: row.password } : {})),
      }
    })
    .filter(({ name, address }) => name !== '' || address !== '')
}
