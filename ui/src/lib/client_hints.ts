import type { ClientHints } from '../data/types'
// @ts-ignore Node tests load this helper directly as TypeScript.
import { with_timeout } from './with_timeout.ts'

export interface UserAgentDataLike {
  brands?: readonly { brand: string }[]
  platform?: string
  getHighEntropyValues?: (hints: string[]) => Promise<{ platformVersion?: string }>
}

export async function read_client_hints(ua_data?: UserAgentDataLike | null, timeout_ms = 300): Promise<ClientHints | null> {
  try {
    const source = ua_data === undefined
      ? (typeof navigator === 'undefined' ? null : (navigator as Navigator & { userAgentData?: UserAgentDataLike }).userAgentData ?? null)
      : ua_data
    if (!source) return null

    const hints: ClientHints = {
      brands: source.brands?.map(item => item.brand).filter((brand): brand is string => typeof brand === 'string') ?? [],
      platform: source.platform ?? '',
      platform_version: '',
    }
    if (source.getHighEntropyValues) {
      try {
        const high_entropy = await with_timeout(() => source.getHighEntropyValues!(['platformVersion']), timeout_ms)
        hints.platform_version = high_entropy.platformVersion ?? ''
      } catch {
        hints.platform_version = ''
      }
    }
    return hints
  } catch {
    return ua_data ? { brands: [], platform: '', platform_version: '' } : null
  }
}
