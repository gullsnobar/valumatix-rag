import { useId, useRef } from 'react'
import { ChevronDown, LogOut } from 'lucide-react'
import { AnimatePresence } from 'motion/react'
import { displayProfile } from '../profile.ts'
import { Popover } from './Popover.tsx'
import { Button } from './ui/Button.tsx'

export function ProfileMenu({ email, open, setOpen, requestSignOut }: {
  email: string
  open: boolean
  setOpen: (open: boolean) => void
  requestSignOut: (trigger: HTMLButtonElement | null) => void
}) {
  const id = useId()
  const trigger = useRef<HTMLButtonElement>(null)
  const profile = displayProfile(email)
  return <div className="popover-anchor profile-anchor">
    <button type="button" className="profile-trigger" ref={trigger} aria-expanded={open} aria-haspopup="true"
      aria-label={'Profile menu for ' + email} aria-controls={open ? id : undefined} onClick={() => setOpen(!open)}>
      <span className="avatar" aria-hidden="true">{profile.initials}</span>
      <span className="profile-trigger-name" aria-hidden="true">{profile.name}</span>
      <ChevronDown className="profile-trigger-chevron" aria-hidden="true" />
    </button>
    <AnimatePresence>{open && <Popover id={id} label="Account" placement="below"
      onClose={() => setOpen(false)} restoreFocusTo={trigger}>
      <div className="profile-card">
        <span className="avatar" aria-hidden="true">{profile.initials}</span>
        <div className="profile-identity">
          <span className="profile-name">{profile.name}</span><span className="muted text-sm" title={email}>{email}</span>
        </div>
      </div>
      <Button variant="ghost" block icon={LogOut} className="sign-out" onClick={() => {
        setOpen(false)
        requestSignOut(trigger.current)
      }}>Sign out</Button>
    </Popover>}</AnimatePresence>
  </div>
}
