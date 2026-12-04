import HealthStatus from './components/HealthStatus'
import { SyntheticBanner } from './components/Common'
import About from './pages/About'
import HistoryPage from './pages/HistoryPage'
import HomePage from './pages/HomePage'
import IncidentPage from './pages/IncidentPage'
import IncidentsPage from './pages/IncidentsPage'
import RunPage from './pages/RunPage'
import { links, useRoute } from './router'
import { VISITOR_LABELS, clearVisitor, setVisitor, useVisitor } from './visitor'

// Pages a shared link may open before a name is chosen (read-only); everything else shows the home page.
const READABLE = new Set(['run', 'incident', 'history'])

export default function App() {
  const visitor = useVisitor()
  const route = useRoute()
  const current = route.page === 'incident' ? 'incidents' : route.page === 'run' ? 'history' : route.page
  const navItem = (page: string, href: string, label: string) => (
    <a href={href} aria-current={current === page ? 'page' : undefined}>
      {label}
    </a>
  )
  return (
    <>
      <SyntheticBanner />
      <header className="topbar">
        <h1>FabricOps</h1>
        <nav aria-label="Main">
          {visitor ? navItem('incidents', links.incidents(), 'Incidents') : null}
          {visitor ? navItem('history', links.history(), 'Run history') : null}
          {navItem('about', links.about(), 'About')}
        </nav>
        <div className="health">
          <HealthStatus />
        </div>
        {visitor ? (
          <div className="account">
            <span>
              Viewing as <strong>{VISITOR_LABELS[visitor]}</strong>
            </span>
            <button
              type="button"
              className="link-button"
              onClick={() => {
                clearVisitor()
                window.location.hash = '/'
              }}
            >
              Switch
            </button>
          </div>
        ) : null}
      </header>
      {!visitor && !READABLE.has(route.page) ? (
        <main>{route.page === 'about' ? <About /> : <HomePage />}</main>
      ) : (
        <main>
          {!visitor ? (
            <p className="callout callout-wait" role="status">
              You are looking at a shared link, read-only.{' '}
              <button type="button" className="link-button" onClick={() => setVisitor('reviewer')}>
                Enter as Reviewer
              </button>{' '}
              to create incidents, run investigations and decide (no sign-in), or{' '}
              <a href="#/">see the home page</a>.
            </p>
          ) : null}
          {route.page === 'incidents' ? <IncidentsPage /> : null}
          {route.page === 'incident' ? <IncidentPage key={route.id} incidentId={route.id} /> : null}
          {route.page === 'run' ? <RunPage key={route.id} runId={route.id} /> : null}
          {route.page === 'history' ? <HistoryPage /> : null}
          {route.page === 'about' ? <About /> : null}
          {route.page === 'notfound' ? (
            <p className="state state-error" role="alert">
              There is no page at <code>{route.path}</code>. <a href={links.incidents()}>Go to incidents</a>
            </p>
          ) : null}
        </main>
      )}
    </>
  )
}
