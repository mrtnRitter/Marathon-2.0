export function account_label(user: { protected: boolean; email: string; display_name: string }): string {
  return user.protected ? 'Server' : user.display_name.trim() || user.email
}

export function can_delete_users(users: { id: string; protected: boolean }[], current_user_id: string | undefined): boolean {
  return users.length > 0 && users.every(user => !user.protected && user.id !== current_user_id)
}
