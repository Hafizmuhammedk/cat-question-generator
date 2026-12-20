import type { QuestionDetail, ReviewIn } from '../types'
import { ReviewMark } from './Badges'
import { Checks } from './Checks'
import { ReviewForm } from './ReviewForm'

const LETTERS = ['A', 'B', 'C', 'D']

interface Props {
  detail: QuestionDetail
  blind: boolean
  reviewer: string
  saving: boolean
  onReview: (review: ReviewIn) => void
}

function answerKeyEvidence(detail: QuestionDetail) {
  const evidence = detail.report.results.find((r) => r.check === 'answer_key')?.evidence ?? {}
  return {
    codeLetters: (evidence.code_matches_options as string[] | undefined) ?? [],
    codeValue: evidence.code_value as number | null | undefined,
    blindChoice: String(evidence.blind_choice ?? '').trim().toUpperCase().replace(')', ''),
    blindValue: (evidence.blind_code_value ?? evidence.blind_value) as number | string | null | undefined,
  }
}

export function QuestionView({ detail, blind, reviewer, saving, onReview }: Props) {
  const { question, reviews } = detail
  const reviewed = reviews.length > 0
  const showPipeline = !blind || reviewed
  const evidence = answerKeyEvidence(detail)

  return (
    <article className="question" aria-labelledby="question-title">
      <header className="question-head">
        <h2 id="question-title">
          {question.spec.topic} <span className="muted">/ {question.spec.subtopic}</span>
        </h2>
        <p className="question-meta">
          target {question.spec.difficulty} · {question.spec.qtype.toUpperCase()} · <code>{question.id}</code> ·{' '}
          {detail.batch}
        </p>
      </header>

      <p className="stem">{question.stem}</p>

      {question.options.length > 0 ? (
        <ol className="options">
          {question.options.map((option, i) => {
            const letter = LETTERS[i]
            return (
              <li key={letter} className={letter === question.answer ? 'is-key' : undefined}>
                <span className="option-letter">{letter}</span>
                <span className="option-text">{option || <em className="muted">(empty)</em>}</span>
                <span className="option-tags">
                  {letter === question.answer && <span className="tag tag-key">key</span>}
                  {showPipeline && evidence.codeLetters.includes(letter) && <span className="tag">code</span>}
                  {showPipeline && evidence.blindChoice === letter && <span className="tag">blind solve</span>}
                </span>
              </li>
            )
          })}
        </ol>
      ) : (
        <p className="tita-answer">
          Type-in answer: <strong>{question.answer}</strong>
        </p>
      )}

      {showPipeline && (
        <p className="computed">
          Generator code computed <strong>{evidence.codeValue ?? '—'}</strong>; blind solver reached{' '}
          <strong>{evidence.blindValue ?? '—'}</strong>.
        </p>
      )}

      <section className="explanation" aria-labelledby="explanation-title">
        <h3 id="explanation-title">Explanation</h3>
        <p>{question.explanation}</p>
      </section>

      {reviewed && (
        <section className="history" aria-labelledby="history-title">
          <h3 id="history-title">Review history</h3>
          <ol>
            {reviews.map((r) => (
              <li key={r.id}>
                <ReviewMark action={r.action} /> {r.reason.replaceAll('_', ' ')} · key{' '}
                {r.key_correct ? 'correct' : 'wrong'} · {r.true_difficulty} · explanation {r.explanation_score}/5 ·{' '}
                {r.reviewer}, {new Date(r.created_at).toLocaleString()}
                {r.notes && <span className="history-notes">{r.notes}</span>}
              </li>
            ))}
          </ol>
        </section>
      )}

      <ReviewForm key={question.id} question={question} reviewer={reviewer} saving={saving} onSubmit={onReview} />

      {showPipeline ? (
        <>
          <Checks report={detail.report} />
          <details className="code">
            <summary>Generator's solution code</summary>
            <pre>{question.solution_code}</pre>
          </details>
        </>
      ) : (
        <p className="blind-note">
          Pipeline verdict hidden until you save a review, so it can't steer your labels. Turn off blind
          labelling in the header to see it now.
        </p>
      )}
    </article>
  )
}
