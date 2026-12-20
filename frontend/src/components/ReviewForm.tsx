import { useState } from 'react'
import type { Difficulty, GeneratedQuestion, ReasonCode, ReviewAction, ReviewIn } from '../types'

const REASONS: { value: ReasonCode; label: string }[] = [
  { value: 'ok', label: 'No problem' },
  { value: 'wrong_key', label: 'Wrong key' },
  { value: 'no_correct_option', label: 'Right answer not among options' },
  { value: 'ambiguous', label: 'Ambiguous' },
  { value: 'duplicate', label: 'Duplicate / copied' },
  { value: 'wrong_difficulty', label: 'Wrong difficulty' },
  { value: 'weak_explanation', label: 'Weak explanation' },
  { value: 'broken', label: 'Broken (unsolvable, contradictory)' },
  { value: 'other', label: 'Other' },
]

// Labels start empty on purpose: a pre-filled "key correct: yes" gets clicked
// through, and these labels are the ground truth for the evaluation.
interface Labels {
  key_correct: boolean | null
  ambiguous: boolean | null
  true_difficulty: Difficulty | null
  explanation_score: number | null
}

const EMPTY: Labels = { key_correct: null, ambiguous: null, true_difficulty: null, explanation_score: null }

interface Props {
  question: GeneratedQuestion
  reviewer: string
  saving: boolean
  onSubmit: (review: ReviewIn) => void
}

function Segmented<T extends string | number | boolean>({
  label,
  value,
  options,
  onChange,
}: {
  label: string
  value: T | null
  options: { value: T; label: string }[]
  onChange: (value: T) => void
}) {
  return (
    <fieldset className="segmented">
      <legend>{label}</legend>
      <div role="radiogroup" aria-label={label}>
        {options.map((option) => (
          <button
            key={String(option.value)}
            type="button"
            role="radio"
            aria-checked={value === option.value}
            onClick={() => onChange(option.value)}
          >
            {option.label}
          </button>
        ))}
      </div>
    </fieldset>
  )
}

export function ReviewForm({ question, reviewer, saving, onSubmit }: Props) {
  const [labels, setLabels] = useState<Labels>(EMPTY)
  const [reason, setReason] = useState<ReasonCode>('ok')
  const [notes, setNotes] = useState('')
  const [editing, setEditing] = useState(false)
  const [editedAnswer, setEditedAnswer] = useState(question.answer)
  const [editedStem, setEditedStem] = useState(question.stem)

  const set = <K extends keyof Labels>(key: K, value: Labels[K]) => setLabels((prev) => ({ ...prev, [key]: value }))
  const complete = Object.values(labels).every((v) => v !== null)
  const rejectBlocked = reason === 'ok'
  const isMcq = question.spec.qtype === 'mcq'

  function submit(action: ReviewAction) {
    if (!complete) return
    const edited =
      action === 'edit' ? { ...question, answer: editedAnswer.trim(), stem: editedStem.trim() } : null
    onSubmit({
      action,
      reason,
      key_correct: labels.key_correct as boolean,
      ambiguous: labels.ambiguous as boolean,
      true_difficulty: labels.true_difficulty as Difficulty,
      explanation_score: labels.explanation_score as number,
      notes: notes.trim(),
      reviewer,
      edited_question: edited,
    })
  }

  return (
    <form className="review-form" onSubmit={(e) => e.preventDefault()} aria-labelledby="review-title">
      <h3 id="review-title">Your review</h3>
      <div className="labels">
        <Segmented
          label="Is the key correct?"
          value={labels.key_correct}
          options={[
            { value: true, label: 'Yes' },
            { value: false, label: 'No' },
          ]}
          onChange={(v) => set('key_correct', v)}
        />
        <Segmented
          label="Ambiguous?"
          value={labels.ambiguous}
          options={[
            { value: false, label: 'No' },
            { value: true, label: 'Yes' },
          ]}
          onChange={(v) => set('ambiguous', v)}
        />
        <Segmented
          label="True difficulty"
          value={labels.true_difficulty}
          options={(['easy', 'medium', 'hard'] as const).map((d) => ({ value: d, label: d }))}
          onChange={(v) => set('true_difficulty', v)}
        />
        <Segmented
          label="Explanation (1–5)"
          value={labels.explanation_score}
          options={[1, 2, 3, 4, 5].map((n) => ({ value: n, label: String(n) }))}
          onChange={(v) => set('explanation_score', v)}
        />
      </div>

      <label className="field">
        <span>Reason</span>
        <select value={reason} onChange={(e) => setReason(e.target.value as ReasonCode)}>
          {REASONS.map((r) => (
            <option key={r.value} value={r.value}>
              {r.label}
            </option>
          ))}
        </select>
      </label>
      <label className="field">
        <span>Notes</span>
        <textarea value={notes} maxLength={2000} rows={2} onChange={(e) => setNotes(e.target.value)} />
      </label>

      {editing && (
        <div className="edit-fields">
          <label className="field">
            <span>Corrected {isMcq ? 'key (A–D)' : 'answer'}</span>
            <input value={editedAnswer} maxLength={isMcq ? 1 : 32} onChange={(e) => setEditedAnswer(e.target.value.toUpperCase())} />
          </label>
          <label className="field">
            <span>Corrected stem</span>
            <textarea value={editedStem} rows={4} onChange={(e) => setEditedStem(e.target.value)} />
          </label>
        </div>
      )}

      <div className="actions">
        <button type="button" className="primary" disabled={!complete || saving} onClick={() => submit('approve')}>
          Approve
        </button>
        {editing ? (
          <button type="button" disabled={!complete || saving || !editedAnswer.trim()} onClick={() => submit('edit')}>
            Save edit
          </button>
        ) : (
          <button type="button" disabled={saving} onClick={() => setEditing(true)}>
            Edit…
          </button>
        )}
        <button
          type="button"
          className="danger"
          disabled={!complete || saving || rejectBlocked}
          title={rejectBlocked ? 'Pick a reason to reject' : undefined}
          onClick={() => submit('reject')}
        >
          Reject
        </button>
        {!complete && <span className="hint">Answer all four labels first.</span>}
        {complete && rejectBlocked && <span className="hint">To reject, pick a reason.</span>}
      </div>
    </form>
  )
}
