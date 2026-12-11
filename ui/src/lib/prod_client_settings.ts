import type { ProdClientSettings } from '../data/types'

export function uses_builtin_proxy(settings: ProdClientSettings): boolean {
  return settings.root_ca_file.trim() !== ''
}

export function prod_client_input(public_url: string, builtin_proxy: boolean, root_ca_file: string): ProdClientSettings {
  return { public_url: public_url.trim(), root_ca_file: builtin_proxy ? root_ca_file.trim() : '' }
}

export function show_prod_client_section(instance_role: string | null | undefined): boolean {
  return instance_role === 'dev'
}
