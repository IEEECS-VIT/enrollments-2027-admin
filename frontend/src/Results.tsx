import { useState, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { SlidersHorizontal, Pencil, Plus, Trophy } from 'lucide-react'
import { Link } from 'react-router-dom'
import { useAction, useApi, useCatalog, useIsGod, useSession, useSettings } from './portal'
import { Modal, PageHeading, roundName } from './ui'
import type { CutoffResult, RoundResult } from './types'
import './results-settings.css'

function applicantName(result: RoundResult) {
  return result.applicant_name?.trim() || 'Name unavailable'
}

function useRoundResults(round: number, userFilter = '') {
  const api = useApi()
  const { config } = useCatalog()
  return useQuery({
    queryKey: ['results', config.current_cycle, round, userFilter],
    queryFn: () => userFilter ? api.userResults(round, userFilter) : api.results(round),
    enabled: round > 0,
  })
}

export default function Results() {
  const isGod = useIsGod()
  const { rounds, domains, config } = useCatalog()
  const settings = useSettings()
  const [round, setRound] = useState(rounds.find((r) => r.status === 'closed')?.number ?? rounds[0]?.number ?? 0)
  const [subdomain, setSubdomain] = useState('')
  const [editing, setEditing] = useState<RoundResult | null>(null)
  const [recording, setRecording] = useState(false)
  const [userInput, setUserInput] = useState('')
  const [userFilter, setUserFilter] = useState('')
  const [cutoffOpen, setCutoffOpen] = useState(false)
  const [summary, setSummary] = useState<CutoffResult | null>(null)
  const selectedRound = rounds.find((r) => r.number === round)
  const closed = selectedRound?.status === 'closed' && !selectedRound.grading_in_progress
  const published = settings.data?.published_rounds.includes(round)
  const editable = isGod && closed && settings.isSuccess && settings.data.current_cycle === config.current_cycle && !published
  const results = useRoundResults(round, userFilter)
  const subs = domains.flatMap((d) => d.subdomains)
  const rows = (results.data ?? []).filter((r) => !r.mcq_pending && !r.written_pending && (!subdomain || r.subdomain_code === subdomain))

  function resetLookup() {
    setUserFilter('')
    setUserInput('')
    setSummary(null)
  }

  function showCutoff(value: CutoffResult) {
    // A cutoff is always for the full subdomain, even after looking up one student.
    resetLookup()
    setSubdomain(value.subdomain)
    setSummary(value)
    setCutoffOpen(false)
  }

  return (
    <>
      <PageHeading title="Results">
        {isGod ? <div className="results-actions">
          <button className="btn" disabled={!editable} onClick={() => setRecording(true)}>
            <Plus size={18} /> Record score
          </button>
          <button className="btn primary" disabled={!editable || !subs.length} onClick={() => setCutoffOpen(true)}>
            <SlidersHorizontal size={18} /> Apply cutoff
          </button>
        </div> : <span className="read-only">Read only</span>}
      </PageHeading>
      <p className="page-hint">Rank follows score. Qualification depends on the cutoff for each subdomain.</p>
      {selectedRound?.grading_in_progress && <p className="settings-notice">MCQ grading is incomplete. <Link to={'/candidates/evaluation?round=' + round}>Open Evaluation</Link></p>}
      {settings.isError && <div className="load-error" role="alert">
        Cannot verify publication status.{' '}
        <button className="btn" onClick={() => void settings.refetch()}>Retry</button>
      </div>}
      {published && <p className="settings-notice">
        {roundName(round)} results are published. {isGod && <>Unpublish them in <Link to="/settings">Settings</Link> before changing scores or cutoffs.</>}
      </p>}
      <section className="panel results-panel">
        <div className="results-toolbar">
          <div className="results-title"><Trophy size={22} /><h2>Leaderboard</h2></div>
          <label className="field">Round
            <select value={round || ''} onChange={(e) => {
              setRound(Number(e.target.value))
              setSummary(null)
              setEditing(null)
              setRecording(false)
              setCutoffOpen(false)
            }}>
              {!rounds.length && <option value="">No rounds</option>}
              {rounds.map((r) => <option key={r.number} value={r.number}>{roundName(r.number)} · {r.status}</option>)}
            </select>
          </label>
          <label className="field">Subdomain
            <select value={subdomain} onChange={(e) => { setSubdomain(e.target.value); setSummary(null) }}>
              <option value="">All subdomains</option>
              {subs.map((s) => <option key={`${s.domain_code}/${s.code}`} value={s.code}>{s.name}</option>)}
            </select>
          </label>
        </div>
        <form className="results-lookup" onSubmit={(e) => {
          e.preventDefault()
          setUserFilter(userInput.trim())
          setSummary(null)
        }}>
          <label className="field">User ID<input value={userInput} onChange={(e) => setUserInput(e.target.value)} placeholder="Find a user's results" /></label>
          <button className="btn" disabled={!userInput.trim()}>Find results</button>
          {userFilter && <button type="button" className="btn" onClick={resetLookup}>Clear</button>}
        </form>
        {summary && !published && <p className="cutoff-summary" role="status">
          {summary.subdomain} cutoff {summary.cutoff}: {summary.qualified} qualified, {summary.disqualified} disqualified, {summary.skipped} skipped.
          {summary.skipped > 0 && ' Retry this cutoff before publishing the round.'}
        </p>}
        {!round ? <p className="empty">No rounds available.</p> : results.isPending ? (
          <p className="empty" role="status">Loading results…</p>
        ) : results.isError ? (
          <div className="empty" role="alert"><p>{results.error.message}</p><button className="btn" onClick={() => void results.refetch()}>Retry</button></div>
        ) : !rows.length ? <p className="empty">No scored applications for this selection.</p> : (
          <div className="results-table-wrap">
            <table className="results-table">
              <thead><tr><th>Rank</th><th>Applicant</th><th>Subdomain</th><th>Score</th><th>Status</th>{isGod && <th>Action</th>}</tr></thead>
              <tbody>{rows.map((r, index) => (
                <tr key={r.application_id}>
                  <td className="result-rank">{userFilter ? '—' : index + 1}</td>
                  <td className="result-applicant">
                    <strong>{applicantName(r)}</strong>
                    <small>{r.user_id ?? 'Unknown user'}</small>
                  </td>
                  <td className="result-subdomain">{subs.find((s) => s.code === r.subdomain_code)?.name ?? r.subdomain_code ?? '—'}</td>
                  <td className="result-score"><strong>{r.score}</strong></td>
                  <td className="result-decision">
                    <span className={'result-status ' + r.status}>{r.status}</span>
                    {r.status !== 'pending' && <small>{r.cutoff == null ? 'Cutoff not recorded' : `Cutoff ${r.cutoff}`}</small>}
                  </td>
                  {isGod && <td className="result-action"><button className="btn" disabled={!editable || !r.user_id} onClick={() => setEditing(r)}><Pencil size={15} /> Edit score</button></td>}
                </tr>
              ))}</tbody>
            </table>
          </div>
        )}
      </section>
      {editable && (editing || recording) && <ScoreEditor round={round} result={editing ?? undefined}
        close={() => { setEditing(null); setRecording(false) }} onSave={() => setSummary(null)} />}
      {editable && cutoffOpen && <CutoffEditor round={round} subs={subs.map((s) => ({ code: s.code, name: s.name }))}
        initial={subdomain} close={() => setCutoffOpen(false)} done={showCutoff} />}
    </>
  )
}

function ScoreEditor({ round, result, close, onSave }: {
  round: number; result?: RoundResult; close: () => void; onSave: () => void
}) {
  const api = useApi()
  const { demo } = useSession()
  const { config } = useCatalog()
  const action = useAction()
  const [scoreText, setScoreText] = useState(result ? String(result.score) : '')
  const unchanged = result && Number(scoreText) === result.score
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    if (unchanged) return
    const score = Number(scoreText)
    const applicationId = result?.application_id ?? String(form.get('application') ?? '').trim()
    const userId = result?.user_id ?? String(form.get('user') ?? '').trim()
    if (applicationId && userId && await action.run(() => api.saveResult(round, applicationId, userId, score), 'Score saved')) {
      onSave()
      close()
    }
  }
  return <Modal title={result ? 'Correct score' : 'Record score'} onClose={() => { if (!action.pending) close() }}>
    <form className="form-stack" onSubmit={submit}>
      {result ? <>
        <p className="result-identity"><strong>{applicantName(result)}</strong> · {result.user_id} · {result.application_id}</p>
        {result.mcq_score != null && <p>This will override the automatic score. Future MCQ grading will keep your manual total.</p>}
        <p>Changing this score resets the status to pending until you apply the cutoff again.</p>
      </> : <p>Enter the application and user IDs for the selected round.</p>}
      {!result && <>
        {demo && config.current_cycle === 2027 && <p className="settings-notice">Sample unscored application for demo mode is APP-125, user STU-125.</p>}
        <label className="field">Application ID<input name="application" pattern=".*\S.*" required /></label>
        <label className="field">User ID<input name="user" pattern=".*\S.*" required /></label>
      </>}
      <label className="field">Score<input name="score" type="number" min="0" max="9999.9" step="any" required value={scoreText} onChange={(e) => setScoreText(e.target.value)} /></label>
      {action.error && <p className="error" role="alert">{action.error}</p>}
      <div className="form-actions"><button type="button" className="btn" onClick={close} disabled={action.pending}>Cancel</button>
        <button className="btn primary" disabled={action.pending || unchanged}>Save score</button></div>
    </form>
  </Modal>
}

function CutoffStats({ round, subdomain }: { round: number; subdomain: string }) {
  // The cutoff covers the full round even when the leaderboard shows one user.
  const results = useRoundResults(round)
  if (results.isPending) return <p role="status">Loading score statistics…</p>
  if (results.isError) return <div className="load-error" role="alert">
    Could not load score statistics.
    <button type="button" className="btn" onClick={() => void results.refetch()}>Retry</button>
  </div>

  const scores = results.data.filter(r => !r.mcq_pending && !r.written_pending && r.subdomain_code === subdomain).map(r => r.score).sort((a, b) => a - b)
  const count = scores.length
  if (!count) return <p role="status">No scores recorded for this subdomain in {roundName(round)}.</p>

  const average = scores.reduce((sum, score) => sum + score, 0) / count
  const variance = scores.reduce((sum, score) => sum + (score - average) ** 2, 0) / count
  function percentile(fraction: number) {
    const position = (count - 1) * fraction
    const lower = Math.floor(position)
    return scores[lower] + (scores[Math.ceil(position)] - scores[lower]) * (position - lower)
  }

  return <dl className="cutoff-stats" aria-label="Score statistics" aria-live="polite">
    <div><dt>Scored</dt><dd>{count}</dd></div>
    <div><dt>Average</dt><dd>{average.toFixed(2)}</dd></div>
    <div><dt title="Population standard deviation">Std. dev.</dt><dd>{Math.sqrt(variance).toFixed(2)}</dd></div>
    {[50, 75, 90].map(p => <div key={p}>
      <dt>{p}th percentile</dt><dd>{percentile(p / 100).toFixed(2)}</dd>
    </div>)}
  </dl>
}

function CutoffEditor({ round, subs, initial, close, done }: {
  round: number; subs: { code: string; name: string }[]; initial: string; close: () => void; done: (r: CutoffResult) => void
}) {
  const api = useApi()
  const action = useAction()
  const [subdomain, setSubdomain] = useState(initial)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    let result: CutoffResult | undefined
    if (await action.run(async () => {
      result = await api.applyCutoff(round, String(form.get('subdomain')), Number(form.get('cutoff')))
    }, 'Cutoff applied') && result) done(result)
  }
  return <Modal title="Apply cutoff" onClose={() => { if (!action.pending) close() }}>
    <form className="form-stack" onSubmit={submit}>
      <p>This affects every scored applicant in the selected subdomain for {roundName(round)}, including applicants outside your search. Scores at or above the cutoff qualify.</p>
      <label className="field">Subdomain<select name="subdomain" required value={subdomain} onChange={e => setSubdomain(e.target.value)}>
        <option value="">Choose subdomain</option>
        {subs.map((s, i) => <option key={`${s.code}-${i}`} value={s.code}>{s.name}</option>)}
      </select></label>
      {subdomain && <CutoffStats round={round} subdomain={subdomain} />}
      <label className="field">Cutoff score<input name="cutoff" type="number" min="0" max="9999.9" step="any" required /></label>
      {action.error && <p className="error" role="alert">{action.error}</p>}
      <div className="form-actions"><button type="button" className="btn" onClick={close} disabled={action.pending}>Cancel</button>
        <button className="btn primary" disabled={action.pending}>Apply cutoff</button></div>
    </form>
  </Modal>
}
