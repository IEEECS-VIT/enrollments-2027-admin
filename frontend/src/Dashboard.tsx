import { useEffect } from 'react'
import {
  ArrowRight,
  ArrowUpRight,
  BookOpen,
  ChevronRight,
  CirclePlus,
  Disc3,
  GitFork,
  GraduationCap,
  Layers3,
  ListMusic,
  RefreshCw,
  Shapes,
  ShieldCheck,
} from 'lucide-react'
import { Link } from 'react-router-dom'
import { useIsFetching, useQuery, useQueryClient } from '@tanstack/react-query'
import { useCatalog, useQuestions, useSession, useSettings } from './portal'
import { Album, roundName, AllLink, PageHeading, RoundBadge } from './ui'

export default function Dashboard() {
  const { domains, rounds, config } = useCatalog()
  const settings = useSettings()
  const { api, notify, admin } = useSession()
  const isGod = admin.role === 'god'
  const counts = useQuery({
    queryKey: ['account-counts'],
    queryFn: () => api.counts(),
    staleTime: 5 * 60 * 1000,
  })
  const questions = useQuestions()
  const busy = useIsFetching() > 0
  const client = useQueryClient()
  const active = rounds.find((r) => r.status === 'active')
  const subCount = domains.reduce((count, d) => count + d.subdomains.length, 0)
  const stats = [
    { label: 'Domains', value: domains.length, icon: Shapes, to: '/domains', color: 'purple' },
    { label: 'Subdomains', value: subCount, icon: GitFork, to: '/domains?expanded=1', color: 'peach' },
    { label: 'Rounds', value: rounds.length, icon: Disc3, to: '/rounds', color: 'mint' },
    { label: 'Questions', value: questions.data?.length, icon: BookOpen, to: '/questions', color: 'pink' },
  ]
  const shortcuts = [
    isGod ? { to: '/domains?new=1', label: 'Add domain', icon: Layers3 }
      : { to: '/candidates/evaluation', label: 'Evaluate submissions', icon: GraduationCap },
    isGod ? { to: '/rounds?new=1', label: 'Create round', icon: ListMusic }
      : { to: '/results', label: 'View results', icon: ListMusic },
    { to: '/questions?new=1', label: 'Add question', icon: CirclePlus },
  ]
  const accounts = [
    { label: 'Students', value: counts.data?.students, icon: GraduationCap, color: 'sky' },
    { label: 'Admins', value: counts.data?.admins, icon: ShieldCheck, color: 'gold' },
  ]
  const start = Math.max(0, Math.min(rounds.findIndex((r) => r === active) - 1, rounds.length - 3))
  const visible = rounds.slice(start, start + 3)
  async function refresh() {
    try {
      await client.invalidateQueries({}, { throwOnError: true })
      notify('Dashboard refreshed')
    } catch {
      notify('Refresh failed. Check your connection.')
    }
  }
  return (
    <>
      <PageHeading title="Dashboard">
        <button className="refresh" disabled={busy} onClick={refresh}>
          <RefreshCw size={16} className={busy ? 'spin' : ''} />
          Refresh
        </button>
      </PageHeading>
      <section className="hero">
        <img className="deck" alt="" src="/turntable.svg" />
        <div className="hero-copy">
          <div className="now">
            <span className={'levels ' + (active ? 'playing' : '')} aria-hidden="true">
              <i />
              <i />
              <i />
              <i />
              <i />
            </span>
            {active ? 'Now playing' : 'On standby'}
          </div>
          <div className="current">
            <h2>{active ? roundName(active.number) : 'No active round'}</h2>
            {active && <RoundBadge status="active" />}
          </div>
          <Link className="btn" to={active ? '/rounds?round=' + active.number : '/rounds'}>
            {active ? 'View round' : isGod ? 'Manage rounds' : 'View rounds'} <ArrowUpRight size={17} />
          </Link>
        </div>
      </section>
      <div className="stats">
        {stats.map(({ label, value, icon: Icon, to, color }) => (
          <Link to={to} key={label} className="panel stat">
            <span className={'stat-icon ' + color}>
              <Icon size={24} strokeWidth={1.85} />
            </span>
            <div>
              <span>{label}</span>
              <strong>{value ?? '—'}</strong>
            </div>
            <ArrowUpRight className="stat-arrow" size={17} />
          </Link>
        ))}
        {accounts.map(({ label, value, icon: Icon, color }) => (
          <div className="panel stat account-stat" key={label}>
            <span className={'stat-icon ' + color}>
              <Icon size={24} strokeWidth={1.85} />
            </span>
            <div>
              <span>{label}</span>
              <strong>{value?.toLocaleString('en-IN') ?? '—'}</strong>
            </div>
          </div>
        ))}
      </div>
      {counts.isError && (
        <div className="load-error" role="alert">
          Could not refresh student and admin counts.
          <button className="btn" onClick={() => void counts.refetch()} disabled={counts.isFetching}>
            Retry
          </button>
        </div>
      )}
      {questions.isError && (
        <div className="load-error">
          Could not load question counts.{' '}
          <button className="btn" onClick={() => void questions.refetch()}>
            Retry
          </button>
        </div>
      )}
      <QuizParticipation />
      <div className="dashboard-bottom">
        <section className="panel">
          <div className="panel-title">
            <h2>Rounds overview</h2>
            <AllLink to="/rounds" />
          </div>
          {visible.length === 0 ? (
            <p className="empty">{isGod ? 'Create your first round to get started.' : 'No rounds yet.'}</p>
          ) : (
            visible.map((r) => {
              const count = questions.data?.filter((q) => q.round_number === r.number).length
              return (
                <Link key={r.number} className="track" to={'/rounds?round=' + r.number}>
                  <Album number={r.number} />
                  <strong>
                    {roundName(r.number)}
                    {r.status === 'closed' && settings.isSuccess && settings.data.current_cycle === config.current_cycle &&
                      settings.data.published_rounds.includes(r.number) &&
                      <small className="published-label">Results published</small>}
                  </strong>
                  <span className="track-count">
                    {count ?? '—'} question{count === 1 ? '' : 's'}
                  </span>
                  <RoundBadge status={r.status} />
                  <ChevronRight size={17} />
                </Link>
              )
            })
          )}
        </section>
        <section className="panel actions-panel">
          <div className="panel-title">
            <h2>Quick actions</h2>
          </div>
          {shortcuts.map(({ label, to, icon: Icon }) => (
            <Link key={to} to={to} className="shortcut">
              <Icon size={20} />
              {label}
              <ArrowRight size={18} />
            </Link>
          ))}
        </section>
      </div>
    </>
  )
}

function QuizParticipation() {
  const { api } = useSession()
  const { config, domains, rounds } = useCatalog()
  const client = useQueryClient()
  const active = rounds.find(r => r.status === 'active')?.number ?? null
  const starts = useQuery({
    queryKey: ['quiz-starts', config.current_cycle, active],
    queryFn: () => api.quizStarts(),
    refetchInterval: 60_000,
    gcTime: 0,
  })
  const { data } = starts
  const changed = data && (data.cycle !== config.current_cycle || data.round_number !== active)
  useEffect(() => {
    // A different admin may have closed or switched rounds while this page was open.
    if (changed) void client.invalidateQueries({ queryKey: ['setup'] })
  }, [changed, client])

  if (active === null || changed) return null
  const names = new Map(domains.map(d => [d.code, d.name]))
  const codes = new Set([...names.keys(), ...Object.keys(data?.by_domain ?? {})])
  return (
    <section className="panel participation" aria-labelledby="participation-title">
      <div className="participation-header">
        <h2 id="participation-title">Round participation <span>{roundName(active)}</span></h2>
        <button className="refresh" onClick={() => void starts.refetch()} disabled={starts.isFetching}
          aria-label="Refresh round participation" title="Check for the latest count · Checks automatically every minute">
          <RefreshCw size={14} className={starts.isFetching ? 'spin' : ''} />
          {starts.isFetching ? 'Checking…' : starts.isError ? 'Retry' : data?.counted_at ?
            'Counted at ' + new Date(data.counted_at).toLocaleTimeString('en-IN', {hour: 'numeric', minute: '2-digit'}) : 'Refresh'}
        </button>
      </div>
      {starts.isError ? <p role="alert">Could not refresh round participation.</p> :
        !data ? <p role="status">Counting students…</p> : <>
          <div className="participation-body">
            <div className="participation-total">
              <strong>{data.total.toLocaleString('en-IN')}</strong>
              Unique students
            </div>
            <dl>
              {[...codes].map(code => {
                const count = data.by_domain[code] ?? 0
                return (
                  <div key={code}>
                    <dt>{names.get(code) ?? code}</dt>
                    <dd>
                      {count.toLocaleString('en-IN')}
                      <span className="participation-meter" aria-hidden="true">
                        <span style={{ width: (data.total ? 100 * count / data.total : 0) + '%' }} />
                      </span>
                    </dd>
                  </div>
                )
              })}
            </dl>
          </div>
          <p>Students count when they open the quiz or task, even before submitting. Each counts once per domain and once overall.</p>
        </>}
    </section>
  )
}
