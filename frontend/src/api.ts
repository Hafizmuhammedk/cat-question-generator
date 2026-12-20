import type { Filters, QuestionDetail, QuestionPage, Review, ReviewIn, Stats } from './types'

// Same origin in both setups: Vite proxies /api in dev, and `qgen serve`
// serves the built console next to the API.
const BASE = '/api'

export class ApiError extends Error {
  readonly status: number

  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, {
      ...init,
      headers: { 'Content-Type': 'application/json', ...init?.headers },
    })
  } catch {
    throw new ApiError(0, 'Cannot reach the API. Is `qgen serve` running?')
  }
  if (!response.ok) {
    throw new ApiError(response.status, await errorMessage(response))
  }
  return (await response.json()) as T
}

async function errorMessage(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown }
    if (typeof body.detail === 'string') return body.detail
    if (Array.isArray(body.detail)) {
      // FastAPI validation errors: [{loc: [...], msg: "..."}]
      return body.detail
        .map((d: { loc?: unknown[]; msg?: string }) => `${(d.loc ?? []).slice(1).join('.')}: ${d.msg}`)
        .join('; ')
    }
  } catch {
    // not JSON; fall through
  }
  return `Request failed (${response.status})`
}

export function listQuestions(filters: Filters, limit = 200): Promise<QuestionPage> {
  const params = new URLSearchParams({ limit: String(limit) })
  if (filters.decision) params.set('decision', filters.decision)
  if (filters.topic) params.set('topic', filters.topic)
  if (filters.reviewed) params.set('reviewed', filters.reviewed === 'yes' ? 'true' : 'false')
  return request<QuestionPage>(`/questions?${params}`)
}

export function getQuestion(id: string): Promise<QuestionDetail> {
  return request<QuestionDetail>(`/questions/${encodeURIComponent(id)}`)
}

export function addReview(id: string, review: ReviewIn): Promise<Review> {
  return request<Review>(`/questions/${encodeURIComponent(id)}/reviews`, {
    method: 'POST',
    body: JSON.stringify(review),
  })
}

export function getStats(): Promise<Stats> {
  return request<Stats>('/stats')
}
