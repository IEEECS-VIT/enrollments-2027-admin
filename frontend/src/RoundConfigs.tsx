import { useState, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { useAction, useApi, useCatalog, useQuestions } from './portal'
import { Confirm, Modal, PageHeading, roundName } from './ui'
import type { RoundConfig, Subdomain } from './types'
import './round-configs.css'

export default function RoundConfigs() {
  const { rounds, domains, config } = useCatalog()
  const api = useApi()
  const [number, setNumber] = useState(rounds[0]?.number ?? 0)
  const round = rounds.find(r => r.number === number)
  const configs = useQuery({queryKey: ['round-configs', config.current_cycle, number], queryFn: () => api.roundConfigs(number), enabled: !!round})
  const questions = useQuestions(number || undefined)
  const [editing, setEditing] = useState<{sub: Subdomain; record?: RoundConfig}>()
  const [removing, setRemoving] = useState<RoundConfig>()
  const [mcq, setMcq] = useState('0')
  const [subjective, setSubjective] = useState('0')
  const action = useAction()
  const close = () => { if (!action.pending) { setEditing(undefined); setRemoving(undefined); action.clear() } }
  const edit = (sub: Subdomain, record?: RoundConfig) => {
    setMcq(String(record?.mcq_count ?? 0)); setSubjective(String(record?.subjective_count ?? 0)); setEditing({sub, record})
  }
  const pool = (code: string, type: 'mcq' | 'subjective') => questions.data?.filter(q => q.subdomain_code === code && q.type === type).length
  async function save(e: FormEvent) {
    e.preventDefault()
    if (!editing) return
    if (await action.run(() => api.saveRoundConfig(number, editing.sub.code, Number(mcq), Number(subjective), editing.record?.last_modified_at), 'Round configuration saved')) setEditing(undefined)
  }
  const counts = editing && [pool(editing.sub.code, 'mcq'), pool(editing.sub.code, 'subjective')]
  return <>
    <PageHeading title="Round configuration" />
    <p className="page-hint config-intro">Choose how many questions each subdomain receives in this cycle. Configurations can be changed while a round is in draft.</p>
    <p className="config-explanation">New attempts use the saved counts; existing attempts keep their assigned questions. Without a configuration, up to 10 MCQs are served. For a written-only pool, up to 10 questions are served in Round 1 and all questions in later rounds.</p>
    {!rounds.length ? <p>No rounds yet. Ask a super admin to <Link to="/rounds">create a round</Link>.</p> : <>
      <div className="config-toolbar"><label className="field config-round">Round <select value={number} onChange={e => setNumber(Number(e.target.value))}>{rounds.map(r => <option key={r.number} value={r.number}>{roundName(r.number)} · {r.status}</option>)}</select></label>{round?.status !== 'draft' && <p className="config-readonly">This round is {round?.status}. Configurations can be edited in draft rounds.</p>}</div>
      {configs.isError || questions.isError ? <p role="alert">Could not load configurations or question counts. <button className="btn" onClick={() => { void configs.refetch(); void questions.refetch() }}>Retry</button></p> : configs.isLoading || questions.isLoading ? <p>Loading configurations…</p> : <>
        {!domains.some(d => d.subdomains.length) && <p>No subdomains yet. Ask a super admin to set them up in Domains.</p>}
        {configs.data?.filter(c => !domains.some(d => d.subdomains.some(s => s.code === c.subdomain_code))).map(c => <section className="panel config-domain config-orphan" key={c.subdomain_code}><h2>Removed subdomain: {c.subdomain_code}</h2><p>{c.mcq_count} MCQ · {c.subjective_count} subjective</p>{round?.status === 'draft' && <button className="btn" onClick={() => setRemoving(c)}>Remove configuration</button>}</section>)}
        {domains.map(domain => <section className="panel config-domain" key={domain.code}><h2 className="config-domain-title">{domain.name}</h2>
          {domain.subdomains.map(sub => {
            const record = configs.data?.find(c => c.subdomain_code === sub.code)
            return <div className="config-item" key={sub.code}>
              <div className="config-details"><h3>{sub.name} <small>({sub.code})</small></h3>
              <p className="config-counts">{record ? `${record.mcq_count} MCQ · ${record.subjective_count} subjective` : 'Default selection (no configuration)'}</p>
              <p className="config-available">Available: {pool(sub.code, 'mcq')} MCQ · {pool(sub.code, 'subjective')} subjective</p>
              {record && (record.mcq_count > (pool(sub.code, 'mcq') ?? 0) || record.subjective_count > (pool(sub.code, 'subjective') ?? 0)) && <p className="config-warning" role="status">The question pool is smaller than the configured counts.</p>}</div>
              {round?.status === 'draft' && <div className="config-actions"><button className="btn" onClick={() => edit(sub, record)}>{record ? 'Edit' : 'Configure'} {sub.name}</button>{record && <button className="btn" onClick={() => setRemoving(record)}>Remove configuration</button>}</div>}
            </div>
          })}
        </section>)}
      </>}
    </>}
    {editing && <Modal title={`Configure ${editing.sub.name}`} onClose={close}><form className="form-stack" onSubmit={save}>
      <label className="field">MCQ questions <input required type="number" min="0" step="1" value={mcq} onChange={e => setMcq(e.target.value)} /></label>
      <label className="field">Subjective questions <input required type="number" min="0" step="1" value={subjective} onChange={e => setSubjective(e.target.value)} /></label>
      <p>Available: {counts?.[0] ?? '—'} MCQ · {counts?.[1] ?? '—'} subjective</p>
      {counts && (Number(mcq) > (counts[0] ?? 0) || Number(subjective) > (counts[1] ?? 0)) && <p role="status">There are fewer questions available than requested. Applicants may receive fewer questions.</p>}
      {Number(mcq) === 0 && Number(subjective) === 0 && <p role="status">With both counts set to zero, applicants cannot start an attempt.</p>}
      {action.error && <p className="error" role="alert">{action.error}</p>}
      <div className="form-actions"><button type="button" className="btn" onClick={close}>Cancel</button><button className="btn primary" disabled={action.pending}>Save configuration</button></div>
    </form></Modal>}
    {removing && <Confirm title="Remove configuration?" description="New attempts will use the default selection. Remove configurations before deleting a round." onClose={close} pending={action.pending} error={action.error} onConfirm={async () => { if (await action.run(() => api.deleteRoundConfig(number, removing.subdomain_code, removing.last_modified_at), 'Configuration removed')) setRemoving(undefined) }} />}
  </>
}
