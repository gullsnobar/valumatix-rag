/** Derive a display name and initials from an account email. */
export function displayProfile(email: string) {
  const local = email.split('@')[0]
  const words = local.split(/[._-]+/).filter(Boolean)
  const initials = local.split(/[._\d-]+/).filter(Boolean)
  const letters = initials.length >= 2
    ? initials[0][0] + initials[1][0] : (initials[0] ?? local).slice(0, 2)
  return {
    initials: letters.toUpperCase(),
    name: words.map((word) => word[0].toUpperCase() + word.slice(1)).join(' ') || local,
  }
}

/** Greet by the time of day and the first name-like word of the email, without digits. */
export function greeting(email: string, now = new Date()): string {
  const hour = now.getHours()
  const part = hour < 12 ? 'Good morning' : hour < 18 ? 'Good afternoon' : 'Good evening'
  const word = email.split('@')[0].split(/[._\d-]+/).find((piece) => /^\p{L}{2,}$/u.test(piece))
  return word ? `${part}, ${word[0].toUpperCase()}${word.slice(1).toLowerCase()}` : part
}
