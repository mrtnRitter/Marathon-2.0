export function validate_preset_input(name: string, description: string): { name?: string; description?: string } {
  const trimmed_name = name.trim()
  if (!trimmed_name) return { name: 'Name fehlt' }
  if (trimmed_name.length > 100) return { name: 'Name ist zu lang (max. 100 Zeichen)' }
  if (description.trim().length > 2000) return { description: 'Beschreibung ist zu lang (max. 2000 Zeichen)' }
  return {}
}
