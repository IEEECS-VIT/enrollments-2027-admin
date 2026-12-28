import { useState, type FormEvent } from 'react'
import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, History, RefreshCw, SlidersHorizontal } from 'lucide-react'
import { useApi, useCatalog } from './portal'
import type { Activity, Filters } from './types'
import { Drawer, PageHeading, roundName } from './ui'
import './activity.css'

const sections: Record<string, string> = {
  admins: 'Admins', domains: 'Domains', rounds: 'Rounds', configuration: 'Round configuration',
  questions: 'Question bank', students: 'Students', candidates: 'Candidates', evaluation: 'Evaluation',
  results: 'Results', settings: 'Settings', exports: 'CSV exports', access: 'Access', operations: 'Failed operations',
}
const time = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata', hour: 'numeric', minute: '2-digit', second: '2-digit', hour12: true,
})
const date = new Intl.DateTimeFormat('en-GB', {
  timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric',
})
function label(key: string) {
  return key.replaceAll('_', ' ').replace(/\bmcqs?\b/g, s => s === 'mcqs' ? 'MCQs' : 'MCQ')
    .replace(/\bhttp\b/g, 'HTTP').replace(/^./, c => c.toUpperCase())
}

function value(v: unknown): string {
  if (v == null || v === '') return '—'
  if (typeof v === 'boolean') return v ? 'On' : 'Off'
  if (Array.isArray(v)) return v.map(value).join(', ') || '—'
  return String(v).replaceAll('_', ' ')
}

function summary(row: Activity) {
  if (row.action === 'contacts_exported') return label(row.target) + ' · ' + row.details.rows + (row.details.rows === 1 ? ' row' : ' rows')
  if (row.action === 'mcqs_graded') return row.details.graded + ' graded · ' + row.details.skipped + ' skipped'
  if (row.action === 'cutoff_applied') return 'Cutoff ' + row.details.cutoff + ' · ' + row.details.qualified + ' qualified'
  if (row.action === 'round_status_changed') return label(String(row.before.status)) + ' → ' + value(row.after.status)
  if (row.module === 'questions' && row.after.type) return label(String(row.after.type)) + ' · ' + row.target.slice(0, 8)
  const field = ['score', 'decision', 'role', 'status'].find(k => k in row.after)
  if (field && field in row.before)
    return row.target + ' · ' + value(row.before[field]) + ' → ' + value(row.after[field])
  return row.target
}

function Details({ id, close }: { id: string; close: () => void }) {
  const api = useApi()
  const { data: row, error, refetch } = useQuery({
    queryKey: ['activity-detail', id], queryFn: () => api.log(id), staleTime: 0, gcTime: 0,
  })
  const fields = row ? Array.from(new Set([...Object.keys(row.before), ...Object.keys(row.after)])) : []
  return <Drawer title="Activity details" onClose={close}>
    {error ? <div className="load-error" role="alert">{error.message}
      <button className="btn" onClick={() => void refetch()}>Retry</button></div>
    : !row ? <p role="status">Loading activity…</p> :
      <div className="form-stack log-details">
        <div className="log-title">
          <h3>{label(row.action)}</h3>
          <span className={'log-state ' + row.status}>{label(row.status)}</span>
        </div>
        <p>{date.format(new Date(row.created_at))} · {time.format(new Date(row.created_at))} IST</p>
        <dl>
          <dt>Admin</dt><dd>{row.actor} · {row.role === 'god' ? 'Super admin' : 'Admin'}</dd>
          <dt>Admin ID</dt><dd>{row.actor_id}</dd>
          <dt>Section</dt><dd>{sections[row.module]}</dd>
          <dt>Target</dt><dd>{row.target}</dd>
          {row.cycle && <><dt>Cycle</dt><dd>{row.cycle}</dd></>}
          {row.round_number && <><dt>Round</dt><dd>{row.round_number}</dd></>}
          {row.subdomain && <><dt>Subdomain</dt><dd>{row.subdomain}</dd></>}
        </dl>
        {!!fields.length && <table aria-label="Changes">
          <thead><tr><th>Field</th><th>Before</th><th>After</th></tr></thead>
          <tbody>{fields.map(key => <tr key={key}>
            <th scope="row">{label(key)}</th><td>{value(row.before[key])}</td><td>{value(row.after[key])}</td>
          </tr>)}</tbody>
        </table>}
        {!!Object.keys(row.details).length && <dl>{Object.entries(row.details).map(([key, val]) =>
          <div key={key}><dt>{label(key)}</dt><dd>{value(val)}</dd></div>
        )}</dl>}
        <small>Event ID · {id}</small>
      </div>}
  </Drawer>
}

export default function ActivityLogs() {
  const api = useApi()
  const { domains } = useCatalog()
  const [filters, setFilters] = useState<Filters>({})
  const [cursors, setCursors] = useState<string[]>([])
  const [more, setMore] = useState(false)
  const [selected, select] = useState('')
  const cursor = cursors.at(-1)
  const query = useQuery({
    queryKey: ['activity', filters, cursor],
    queryFn: () => api.logs(cursor ? { ...filters, cursor } : filters),
    staleTime: 0, gcTime: 0,
  })
  const data = query.data
  const next = data?.next_cursor

  function apply(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const params: Filters = {}
    new FormData(e.currentTarget).forEach((v, k) => {
      if (String(v).trim()) params[k] = String(v).trim()
    })
    if (params.action) params.action = params.action.toLowerCase().replaceAll(' ', '_')
    setFilters(params)
    setCursors([])
  }

  return <section className="activity">
    <PageHeading title="Activity logs">
      <button className="btn" disabled={query.isFetching} onClick={() => {
        if (cursors.length) setCursors([])
        else void query.refetch()
      }}><RefreshCw size={16}/> Refresh</button>
    </PageHeading>
    <div className="panel log-panel">
      <form onSubmit={apply} onReset={() => { setFilters({}); setCursors([]); setMore(false) }}>
        <label className="field">Admin<input name="admin" placeholder="Name or admin ID" maxLength={120}/></label>
        <label className="field">Section<select name="module">
          <option value="">All sections</option>
          {Object.entries(sections).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
        </select></label>
        <label className="field">Status<select name="status">
          <option value="">All statuses</option>
          {['success', 'partial', 'failed', 'denied'].map(s => <option key={s} value={s}>{label(s)}</option>)}
        </select></label>
        <div className="log-extra" hidden={!more}>
          <label className="field">Activity<input name="action" placeholder="e.g. Score updated" maxLength={80}/></label>
          <label className="field">From (IST)<input name="start" type="date"/></label>
          <label className="field">To (IST)<input name="end" type="date"/></label>
          <label className="field">Cycle<input name="cycle" type="number" min="1000" max="9999" placeholder="All cycles"/></label>
          <label className="field">Round<input name="round" type="number" min="1" max="99" placeholder="All rounds"/></label>
          <label className="field">Subdomain<input name="subdomain" list="log-subs" placeholder="Subdomain code" maxLength={120}/>
            <datalist id="log-subs">{domains.flatMap(d => d.subdomains.map(s =>
              <option key={s.code} value={s.code}>{s.name}</option>))}</datalist>
          </label>
        </div>
        <div className="log-controls">
          <button type="button" className="btn" aria-expanded={more} onClick={() => setMore(!more)}>
            <SlidersHorizontal size={16}/>{more ? 'Fewer filters' : 'More filters'}
          </button>
          <button type="submit" className="btn primary">Apply</button>
          <button type="reset" className="all-link">Clear</button>
        </div>
      </form>
      <div className="log-row log-head" aria-hidden="true">
        <span>Time (IST)</span><span>Admin</span><span>Activity</span><span>Details</span><span>Status</span>
      </div>
      {query.isError ? <div className="empty" role="alert"><p>{query.error.message}</p>
        <button className="btn" onClick={() => void query.refetch()}>Retry</button></div>
      : !data ? <div className="empty" role="status">Loading activity…</div>
      : !data.items.length ? <div className="empty" role="status"><History size={24}/>
        <p>{next ? 'No matches in this page. Continue to older activity.' :
          Object.keys(filters).length ? 'No matching activity.' : 'No activity recorded yet.'}</p></div>
      : data.items.map(row => {
        const stamp = new Date(row.created_at)
        return <button key={row.id} className="log-row log-event" onClick={() => select(row.id)}>
          <time dateTime={row.created_at}>{time.format(stamp)}<small>{date.format(stamp)}</small></time>
          <span>{row.actor}<small>{row.role === 'god' ? 'Super admin' : 'Admin'}</small></span>
          <span><b>{label(row.action)}</b><small>{sections[row.module]}</small></span>
          <span>{summary(row)}<small>{[row.round_number && roundName(row.round_number), row.subdomain].filter(Boolean).join(' · ')}</small></span>
          <span className={'log-state ' + row.status}>{label(row.status)}</span>
          <ChevronRight size={17} />
        </button>
      })}
      <footer>
        <span>Page {cursors.length + 1} · {data?.items.length ?? 0} {data?.items.length === 1 ? 'entry' : 'entries'}</span>
        <button className="icon-btn" aria-label="Newer activity" disabled={!cursors.length || query.isFetching}
          onClick={() => setCursors(cursors.slice(0, -1))}><ChevronLeft size={18}/></button>
        <button className="icon-btn" aria-label="Older activity" disabled={!next || query.isFetching}
          onClick={() => next && setCursors([...cursors, next])}><ChevronRight size={18}/></button>
      </footer>
    </div>
    {selected && <Details id={selected} close={() => select('')}/>}
  </section>
}
