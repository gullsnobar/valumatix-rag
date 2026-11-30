import { lazy, Suspense } from 'react'
import { BrowserRouter, Navigate, Route, Routes, useLocation } from 'react-router'
import { AppShell } from './components/AppShell.tsx'
import { AskPage } from './components/AskPage.tsx'
import { Button } from './components/ui/Button.tsx'
import { Card } from './components/ui/Card.tsx'
import { EmptyState } from './components/ui/EmptyState.tsx'
import { Skeleton } from './components/ui/Skeleton.tsx'
import { useAuth } from './hooks/auth.ts'

// Ask is the landing route. The other screens load on first visit.
const AuthPage = lazy(() => import('./components/AuthPage.tsx').then((module) => ({ default: module.AuthPage })))
const DocumentsPage = lazy(() => import('./components/DocumentsPage.tsx').then((module) => ({ default: module.DocumentsPage })))
const InsightsPage = lazy(() => import('./components/InsightsPage.tsx').then((module) => ({ default: module.InsightsPage })))

function Splash() {
  return <main className="splash"><div className="splash-panel"><Skeleton lines={3} label="Loading PolicyDesk RAG" /></div></main>
}

function ProtectedRoute() {
  const auth = useAuth()
  const location = useLocation()
  if (auth.status === 'anonymous') return <Navigate to="/login" state={{ from: location.pathname }} replace />
  if (auth.status === 'ready' && auth.user) return <AppShell key={auth.user.id} user={auth.user} />
  if (auth.status !== 'error') return <Splash />
  return (
    <main className="splash">
      <Card padded className="splash-panel">
        <EmptyState tone="error" title="Could not verify your session."
          description="Check your connection and try again, or sign in again."
          actions={<>
            <Button onClick={auth.retry}>Retry</Button>
            <Button variant="ghost" onClick={auth.logout}>Sign out</Button>
          </>} />
      </Card>
    </main>
  )
}

export default function App() {
  return (
    <BrowserRouter>
      <Suspense fallback={<Splash />}>
        <Routes>
          <Route path="/login" element={<AuthPage key="login" mode="login" />} />
          <Route path="/signup" element={<AuthPage key="signup" mode="signup" />} />
          <Route element={<ProtectedRoute />}>
            <Route index element={<AskPage />} />
            <Route path="documents" element={<DocumentsPage />} />
            <Route path="insights" element={<InsightsPage />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </Suspense>
    </BrowserRouter>
  )
}
