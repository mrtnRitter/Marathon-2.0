export interface PresetSettingLists {
  locked_keys: string[]
  hidden_keys: string[]
}

export interface PresetSettingFlags {
  show_controls: boolean
  locked: boolean
  hidden: boolean
}

export function normalize_preset_setting_lists(
  setting_order: string[],
  locked_keys: string[],
  hidden_keys: string[],
  is_standard = false,
): PresetSettingLists {
  if (is_standard) return { locked_keys: [], hidden_keys: [] }
  const hidden = new Set(hidden_keys)
  const locked = new Set([...locked_keys, ...hidden_keys])
  return {
    locked_keys: setting_order.filter(key => locked.has(key)),
    hidden_keys: setting_order.filter(key => hidden.has(key)),
  }
}

export function preset_setting_flags(
  key: string,
  locked_keys: string[],
  hidden_keys: string[],
  is_standard = false,
): PresetSettingFlags {
  const hidden = !is_standard && hidden_keys.includes(key)
  return {
    show_controls: !is_standard,
    locked: !is_standard && (hidden || locked_keys.includes(key)),
    hidden,
  }
}

export function update_preset_setting(
  setting_order: string[],
  locked_keys: string[],
  hidden_keys: string[],
  key: string,
  control: 'lock' | 'eye',
  enabled: boolean,
  is_standard = false,
): PresetSettingLists {
  const current = normalize_preset_setting_lists(setting_order, locked_keys, hidden_keys, is_standard)
  if (is_standard || !setting_order.includes(key)) return current

  const locked = new Set(current.locked_keys)
  const hidden = new Set(current.hidden_keys)
  if (control === 'eye') {
    if (enabled) {
      hidden.add(key)
      locked.add(key)
    } else {
      hidden.delete(key)
    }
  } else if (enabled || hidden.has(key)) {
    locked.add(key)
  } else {
    locked.delete(key)
  }

  return normalize_preset_setting_lists(setting_order, [...locked], [...hidden])
}
