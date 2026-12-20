import { useCallback, useEffect, useMemo, useState } from 'react'

import { addReview, getQuestion, getStats, listQuestions } from './api'
import { QuestionView } from './components/QuestionView'
import { Queue } from './components/Queue'
import type { Decision, Filters, QuestionDetail, QuestionSummary, ReviewIn, Stats } from './types'

type Load<T> = { status: 'loading' } | { status: 'error'; error: string } | { status: 'ready'; data: T }

const NO_FILTERS: Filters = { decision: '', reviewed: '', topic: '' }
const DECISIONS: { value: Decision; label: string }[] = [
  { value: 'needs_review', label: 'needs review' },
  { value: 'auto_reject', label: 'auto reject' },
  { value: 'auto_pass', label: 'auto pass' },
]

function useStoredState<T>(key: string, initial: T): [T, (value: T) => void] {
  const [value, setValue] = useState<T>(() => {
    try {
      const stored = localStorage.getItem(key)
      return stored === null ? initial : (JSON.parse(stored) as T)
    } catch {
      return initial
    }
  })
  const store = useCallback(
    (next: T) => {
      setValue(next)
      localStorage.setItem(key, JSON.stringify(next))
    },
    [key],
  )
  return [value, store]
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : 'Something went wrong.'
}

// The next question still waiting for a review, after the current one.
function nextUnreviewed(items: QuestionSummary[], currentId: string): string | null {
  const start = items.findIndex((item) => item.id === currentId)
  const ordered = [...items.slice(start + 1), ...items.slice(0, Math.max(start, 0))]
  return ordered.find((item) => item.review_count === 0 && item.id !== currentId)?.id ?? null
}

export default function App() {
  const [blind, setBlind] = useStoredState('qgen.blind', true)
  const [reviewer, setReviewer] = useStoredState('qgen.reviewer', '')
  const [filters, setFilters] = useState<Filters>(NO_FILTERS)
  const [page, setPage] = useState<Load<QuestionSummary[]>>({ status: 'loading' })
  const [topics, setTopics] = useState<string[]>([])
  const [stats, setStats] = useState<Stats | null>(null)
  // ?q=<id> opens a question directly, which makes links to examples easy.
  const [selectedId, setSelectedId] = useState<string | null>(() => new URLSearchParams(location.search).get('q'))
  // Tagged with the id it was loaded for, so a stale result never shows.
  const [loaded, setLoaded] = useState<{ id: string; load: Load<QuestionDetail> } | null>(null)
  const [saving, setSaving] = useState(false)
  const [saveError, setSaveError] = useState<string | null>(null)
  const [version, setVersion] = useState(0)

  // In blind mode the decision filter would give the verdict away.
  const effectiveFilters = useMemo(() => (blind ? { ...filters, decision: '' as const } : filters), [blind, filters])

  useEffect(() => {
    let cancelled = false
    listQuestions(effectiveFilters)
      .then((result) => {
        if (cancelled) return
        setPage({ status: 'ready', data: result.items })
        if (!effectiveFilters.topic) {
          setTopics((prev) => [...new Set([...prev, ...result.items.map((item) => item.topic)])].sort())
        }
        setSelectedId((current) =>
          current && result.items.some((item) => item.id === current)
            ? current
            : (result.items.find((item) => item.review_count === 0) ?? result.items[0])?.id ?? null,
        )
      })
      .catch((error: unknown) => {
        if (!cancelled) setPage({ status: 'error', error: message(error) })
      })
    getStats()
      .then((result) => {
        if (!cancelled) setStats(result)
      })
      .catch(() => {
        // The queue shows the connection error; the header just stays empty.
      })
    return () => {
      cancelled = true
    }
  }, [effectiveFilters, version])

  useEffect(() => {
    if (!selectedId) return
    let cancelled = false
    getQuestion(selectedId)
      .then((result) => {
        if (!cancelled) setLoaded({ id: selectedId, load: { status: 'ready', data: result } })
      })
      .catch((error: unknown) => {
        if (!cancelled) setLoaded({ id: selectedId, load: { status: 'error', error: message(error) } })
      })
    return () => {
      cancelled = true
    }
  }, [selectedId, version])

  // After a save the same question reloads; keep showing it meanwhile.
  const detail: Load<QuestionDetail> | null = !selectedId
    ? null
    : loaded?.id === selectedId
      ? loaded.load
      : { status: 'loading' }

  // Risk order (needs_review first) would hint at the verdict, so blind mode
  // sorts by id instead. Ids are hashes, which makes that a stable shuffle.
  const items = useMemo(() => {
    if (page.status !== 'ready') return []
    return blind ? [...page.data].sort((a, b) => a.id.localeCompare(b.id)) : page.data
  }, [page, blind])

  async function saveReview(review: ReviewIn) {
    if (!selectedId) return
    setSaving(true)
    setSaveError(null)
    try {
      await addReview(selectedId, review)
      const next = nextUnreviewed(items, selectedId)
      if (next) setSelectedId(next)
      setVersion((v) => v + 1)
    } catch (error) {
      setSaveError(message(error))
    } finally {
      setSaving(false)
    }
  }

  const reviewerName = reviewer.trim() || 'reviewer'

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand">
          <h1>Question review</h1>
          {stats && (
            <p className="stats">
              <strong>{stats.reviewed}</strong> of {stats.total} reviewed
              {!blind && (
                <>
                  <span className="dot">·</span>
                  {DECISIONS.map((d) => `${stats.by_decision[d.value] ?? 0} ${d.label}`).join(', ')}
                </>
              )}
            </p>
          )}
        </div>
        <div className="settings">
          <label className="field inline">
            <span>Reviewer</span>
            <input
              value={reviewer}
              maxLength={50}
              placeholder="your name"
              onChange={(e) => setReviewer(e.target.value)}
            />
          </label>
          <label className="toggle">
            <input type="checkbox" checked={blind} onChange={(e) => setBlind(e.target.checked)} />
            <span>Blind labelling</span>
          </label>
        </div>
      </header>

      <div className="panes">
        <aside className="sidebar" aria-label="Queue">
          <div className="filters">
            <select
              aria-label="Pipeline decision"
              value={effectiveFilters.decision}
              disabled={blind}
              title={blind ? 'Hidden while blind labelling is on' : undefined}
              onChange={(e) => setFilters({ ...filters, decision: e.target.value as Filters['decision'] })}
            >
              <option value="">All decisions</option>
              {DECISIONS.map((d) => (
                <option key={d.value} value={d.value}>
                  {d.label}
                </option>
              ))}
            </select>
            <select
              aria-label="Review status"
              value={filters.reviewed}
              onChange={(e) => setFilters({ ...filters, reviewed: e.target.value as Filters['reviewed'] })}
            >
              <option value="">Any status</option>
              <option value="no">Not reviewed</option>
              <option value="yes">Reviewed</option>
            </select>
            <select
              aria-label="Topic"
              value={filters.topic}
              onChange={(e) => setFilters({ ...filters, topic: e.target.value })}
            >
              <option value="">All topics</option>
              {topics.map((topic) => (
                <option key={topic} value={topic}>
                  {topic}
                </option>
              ))}
            </select>
          </div>
          {page.status === 'loading' && <p className="queue-empty">Loading questions…</p>}
          {page.status === 'error' && (
            <div className="error" role="alert">
              <p>{page.error}</p>
              <button type="button" onClick={() => setVersion((v) => v + 1)}>
                Try again
              </button>
            </div>
          )}
          {page.status === 'ready' && (
            <Queue items={items} selectedId={selectedId} blind={blind} onSelect={setSelectedId} />
          )}
        </aside>

        <main className="main">
          {saveError && (
            <p className="error" role="alert">
              Review not saved: {saveError}
            </p>
          )}
          {detail === null && page.status === 'ready' && (
            <p className="placeholder">
              {items.length === 0
                ? 'Nothing here yet. Load a batch with `qgen load <batch.jsonl>`.'
                : 'Pick a question from the queue.'}
            </p>
          )}
          {detail?.status === 'loading' && <p className="placeholder">Loading question…</p>}
          {detail?.status === 'error' && (
            <p className="error" role="alert">
              {detail.error}
            </p>
          )}
          {detail?.status === 'ready' && (
            <QuestionView
              detail={detail.data}
              blind={blind}
              reviewer={reviewerName}
              saving={saving}
              onReview={saveReview}
            />
          )}
        </main>
      </div>
    </div>
  )
}
