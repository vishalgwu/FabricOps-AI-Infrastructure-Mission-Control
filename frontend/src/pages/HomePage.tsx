import { setVisitor, type VisitorName } from '../visitor'
import ExampleRuns from '../components/ExampleRuns'
import { links } from '../router'

const ENTRIES: { name: VisitorName; title: string; text: string }[] = [
  {
    name: 'reviewer',
    title: 'Enter as Reviewer',
    text: 'For hiring managers and anyone looking at the project. Full access: create incidents, run investigations, approve or reject proposals.',
  },
  {
    name: 'owner',
    title: 'Enter as Owner',
    text: "The project owner's view. The same full access; your actions are recorded as the owner's.",
  },
]

export default function HomePage() {
  return (
    <section className="home">
      <h2>FabricOps: evidence-grounded AI infrastructure investigation</h2>
      <p>
        An assistant that investigates infrastructure incidents the careful way. It collects read-only telemetry,
        retrieves runbooks, asks a language model for hypotheses, and then checks every claim against the evidence. It
        abstains when the data is stale, and it only <em>proposes</em> next steps: a human approves, and nothing is
        ever executed.
      </p>
      <p className="hint">
        No sign-in. Pick how you want to look around; you can switch at any time. Investigations call a real model, so
        each visitor has a small hourly limit and the site has a daily cap.
      </p>
      <div className="entries">
        {ENTRIES.map((e) => (
          <button key={e.name} type="button" className="entry" onClick={() => setVisitor(e.name)}>
            <strong>{e.title}</strong>
            <span>{e.text}</span>
          </button>
        ))}
      </div>
      <ExampleRuns />
      <p>
        <a href={links.about()}>About the project</a> ·{' '}
        <a href="https://github.com/vishalgwu/FabricOps-AI-Infrastructure-Mission-Control" target="_blank" rel="noreferrer">
          Source code on GitHub
        </a>
      </p>
    </section>
  )
}
