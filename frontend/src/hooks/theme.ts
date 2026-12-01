import { useEffect, useState } from 'react'

export type Theme = 'light' | 'dark'
const themeKey = 'tarnwick-theme'

/** Return the saved theme, or the device preference until the user picks one. */
export function readTheme(): Theme {
  const saved = localStorage.getItem(themeKey)
  if (saved === 'light' || saved === 'dark') return saved
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'
}

export function applyTheme(theme: Theme) {
  document.documentElement.dataset.theme = theme
}

export function useTheme() {
  const [theme, setTheme] = useState(readTheme)
  useEffect(() => {
    function syncTheme(event: StorageEvent) {
      if (event.key === themeKey || event.key === null) {
        const next = readTheme()
        applyTheme(next)
        setTheme(next)
      }
    }
    window.addEventListener('storage', syncTheme)
    return () => window.removeEventListener('storage', syncTheme)
  }, [])

  function select(next: Theme) {
    localStorage.setItem(themeKey, next)
    applyTheme(next)
    setTheme(next)
  }
  return { theme, select }
}
