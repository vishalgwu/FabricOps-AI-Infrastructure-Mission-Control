import { useEffect, useState } from 'react'
import { api } from '../api/client'
import { links } from '../router'
import { getVisitor, setVisitor } from '../visitor'
import { type Example, pickExamples } from '../examples'
import { StatusBadge } from './Common'

export default function ExampleRuns() {
  const [examples, setExamples] = useState<Example[] | null>(null)
  useEffect(() => {
    const ctrl = new AbortController()
    api
      .listRuns(100, 0, ctrl.signal)
      .then((list) => setExamples(pickExamples(list.items)))
      .catch(() => setExamples([]))
    return () => ctrl.abort()
  }, [])
  if (!examples || examples.length === 0) return null
  return (
    <section className="examples" aria-label="Example investigations">
      <h3>Or look at finished investigations first</h3>
      <ul>
        {examples.map((e) => (
          <li key={e.run.id}>
            <a
              href={links.run(e.run.id)}
              onClick={() => {
                if (!getVisitor()) setVisitor('reviewer')
              }}
            >
              <span className="example-head">
                <strong>{e.title}</strong> <StatusBadge status={e.run.status} />
              </span>
              <span className="example-incident">{e.run.incident_title}</span>
              <span>{e.text}</span>
            </a>
          </li>
        ))}
      </ul>
    </section>
  )
}
