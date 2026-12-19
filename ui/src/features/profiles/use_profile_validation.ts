import { useEffect, useMemo, useState } from 'react'
import { validate_profile_values } from '../../data/api'
import { create_profile_validator, type ProfileValidationState } from '../../lib/profile_validation'

const pending: ProfileValidationState = { status: 'pending', errors: {} }
const unavailable: ProfileValidationState = { status: 'unavailable', errors: {} }

/** Validate the current draft; a null kind disables requests. */
export function use_profile_validation(module_type_id: string, kind: string | null, values: Record<string, unknown>): ProfileValidationState {
  const draft = useMemo(() => kind === null ? null : { module_type_id, kind, values }, [module_type_id, kind, values])
  const [result, set_result] = useState<{ draft: NonNullable<typeof draft>; state: ProfileValidationState } | null>(null)

  useEffect(() => {
    if (draft === null) return
    const validator = create_profile_validator({
      request: (next_values, signal) => validate_profile_values({ ...draft, values: next_values }, signal),
      on_state: state => set_result({ draft, state }),
    })
    validator.schedule(draft.values)
    return () => validator.dispose()
  }, [draft])

  // Never expose a previous draft's result before the scheduling effect runs.
  return draft === null ? unavailable : result?.draft === draft ? result.state : pending
}
