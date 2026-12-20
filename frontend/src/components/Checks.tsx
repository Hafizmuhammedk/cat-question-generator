import type { CheckResult, Severity, ValidationReport } from '../types'
import { DecisionBadge, SeverityMark } from './Badges'

const ORDER: Severity[] = ['fail', 'warn', 'info']

function worst(result: CheckResult): Severity | 'ok' {
  return ORDER.find((s) => result.flags.some((f) => f.severity === s)) ?? 'ok'
}

interface Match {
  id: string
  source: string
  cosine: number
  text_overlap: number
  text: string
}

function Evidence({ result }: { result: CheckResult }) {
  const { matches, ...rest } = result.evidence as { matches?: Match[] } & Record<string, unknown>
  const entries = Object.entries(rest).filter(([, v]) => v !== null && v !== '' && !(Array.isArray(v) && v.length === 0))
  return (
    <details className="evidence">
      <summary>evidence</summary>
      {matches && matches.length > 0 && (
        <ul className="matches">
          {matches.map((m) => (
            <li key={m.id}>
              <span className="match-meta">
                {m.source === 'bank' ? 'generated' : 'AQuA'} {m.id} · cosine {m.cosine.toFixed(2)} ·
                overlap {m.text_overlap.toFixed(2)}
              </span>
              <span className="match-text">{m.text}</span>
            </li>
          ))}
        </ul>
      )}
      {entries.length > 0 && (
        <dl>
          {entries.map(([key, value]) => (
            <div key={key}>
              <dt>{key.replaceAll('_', ' ')}</dt>
              <dd>{typeof value === 'object' ? JSON.stringify(value) : String(value)}</dd>
            </div>
          ))}
        </dl>
      )}
    </details>
  )
}

export function Checks({ report }: { report: ValidationReport }) {
  return (
    <section className="checks" aria-labelledby="checks-title">
      <header className="section-head">
        <h3 id="checks-title">Pipeline checks</h3>
        <DecisionBadge decision={report.decision} />
      </header>
      <ul>
        {report.results.map((result) => (
          <li key={result.check} className="check">
            <div className="check-head">
              <SeverityMark severity={worst(result)} />
              <span className="check-name">{result.check.replaceAll('_', ' ')}</span>
            </div>
            {result.flags.length > 0 && (
              <ul className="flags">
                {result.flags.map((flag) => (
                  <li key={flag.code} className={`flag flag-${flag.severity}`}>
                    <code>{flag.code}</code> {flag.message}
                  </li>
                ))}
              </ul>
            )}
            <Evidence result={result} />
          </li>
        ))}
      </ul>
    </section>
  )
}
