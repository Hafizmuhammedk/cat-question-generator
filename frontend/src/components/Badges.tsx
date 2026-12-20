import type { Decision, ReviewAction, Severity } from '../types'

const DECISION_LABEL: Record<Decision, string> = {
  auto_pass: 'pass',
  needs_review: 'review',
  auto_reject: 'reject',
}

export function DecisionBadge({ decision }: { decision: Decision }) {
  return <span className={`badge badge-${decision}`}>{DECISION_LABEL[decision]}</span>
}

export function SeverityMark({ severity }: { severity: Severity | 'ok' }) {
  return <span className={`sev sev-${severity}`}>{severity === 'ok' ? 'ok' : severity}</span>
}

const ACTION_LABEL: Record<ReviewAction, string> = {
  approve: 'approved',
  edit: 'edited',
  reject: 'rejected',
}

export function ReviewMark({ action }: { action: ReviewAction | null }) {
  if (!action) return <span className="review-mark review-none">unreviewed</span>
  return <span className={`review-mark review-${action}`}>{ACTION_LABEL[action]}</span>
}
