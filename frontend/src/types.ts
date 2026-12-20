// Mirrors the backend's Pydantic models (backend/qgen/schemas.py, store.py).

export type Decision = 'auto_pass' | 'needs_review' | 'auto_reject'
export type Difficulty = 'easy' | 'medium' | 'hard'
export type Severity = 'info' | 'warn' | 'fail'
export type ReviewAction = 'approve' | 'edit' | 'reject'
export type ReasonCode =
  | 'ok'
  | 'wrong_key'
  | 'no_correct_option'
  | 'ambiguous'
  | 'duplicate'
  | 'wrong_difficulty'
  | 'weak_explanation'
  | 'broken'
  | 'other'

export interface QuestionSpec {
  topic: string
  subtopic: string
  difficulty: Difficulty
  qtype: 'mcq' | 'tita'
}

export interface GeneratedQuestion {
  id: string
  spec: QuestionSpec
  stem: string
  options: string[]
  answer: string
  explanation: string
  solution_code: string
  concepts: string[]
  claimed_difficulty: Difficulty
}

export interface Flag {
  code: string
  severity: Severity
  message: string
}

export interface CheckResult {
  check: string
  flags: Flag[]
  evidence: Record<string, unknown>
}

export interface ValidationReport {
  question_id: string
  results: CheckResult[]
  decision: Decision
  reasons: string[]
}

export interface ReviewIn {
  action: ReviewAction
  reason: ReasonCode
  key_correct: boolean
  ambiguous: boolean
  true_difficulty: Difficulty
  explanation_score: number
  notes: string
  reviewer: string
  edited_question?: GeneratedQuestion | null
}

export interface Review extends ReviewIn {
  id: number
  question_id: string
  created_at: string
}

export interface QuestionSummary {
  id: string
  batch: string
  topic: string
  subtopic: string
  difficulty: Difficulty
  qtype: 'mcq' | 'tita'
  decision: Decision
  stem: string
  reasons: string[]
  review_action: ReviewAction | null
  review_count: number
}

export interface QuestionPage {
  items: QuestionSummary[]
  total: number
  limit: number
  offset: number
}

export interface QuestionDetail {
  batch: string
  question: GeneratedQuestion
  report: ValidationReport
  reviews: Review[]
}

export interface Stats {
  total: number
  reviewed: number
  by_decision: Partial<Record<Decision, number>>
  by_review_action: Partial<Record<ReviewAction, number>>
}

export interface Filters {
  decision: Decision | ''
  reviewed: '' | 'yes' | 'no'
  topic: string
}
