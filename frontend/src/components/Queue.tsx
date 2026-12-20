import type { QuestionSummary } from '../types'
import { DecisionBadge, ReviewMark } from './Badges'

interface Props {
  items: QuestionSummary[]
  selectedId: string | null
  blind: boolean
  onSelect: (id: string) => void
}

export function Queue({ items, selectedId, blind, onSelect }: Props) {
  if (items.length === 0) {
    return <p className="queue-empty">No questions match these filters.</p>
  }
  return (
    <ol className="queue" aria-label="Questions">
      {items.map((item, index) => (
        <li key={item.id}>
          <button
            type="button"
            className="queue-row"
            aria-current={item.id === selectedId}
            onClick={() => onSelect(item.id)}
          >
            <span className="queue-index">{index + 1}</span>
            <span className="queue-body">
              <span className="queue-meta">
                {item.subtopic}
                <span className="dot">·</span>
                {item.difficulty}
                <span className="dot">·</span>
                {item.qtype.toUpperCase()}
              </span>
              <span className="queue-stem">{item.stem}</span>
            </span>
            <span className="queue-status">
              {/* In blind mode the pipeline's verdict stays hidden until you've reviewed. */}
              {(!blind || item.review_action) && <DecisionBadge decision={item.decision} />}
              <ReviewMark action={item.review_action} />
            </span>
          </button>
        </li>
      ))}
    </ol>
  )
}
