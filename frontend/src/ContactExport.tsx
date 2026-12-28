import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useApi, useCatalog } from './portal'
import { ApiError, type Filters } from './types'
import { Modal, roundName } from './ui'

export default function ContactExport({ initialSubdomain, close }: {
  initialSubdomain: string; close: () => void
}) {
  const api = useApi()
  const { config, domains, rounds } = useCatalog()
  const [selection, setSelection] = useState('accepted')
  const [round, setRound] = useState(rounds.find(r => r.status === 'closed')?.number ?? rounds[0]?.number)
  const [domain, setDomain] = useState('')
  const [subdomain, setSubdomain] = useState(initialSubdomain)
  const qualified = selection === 'qualified'
  const subs = domains.filter(d => !domain || d.code === domain).flatMap(d => d.subdomains)
  const filters: Filters = { selection }
  if (qualified && round) filters.round = String(round)
  if (domain) filters.domain = domain
  if (subdomain) filters.subdomain = subdomain

  const preview = useQuery({
    queryKey: ['contact-export', config.current_cycle, filters],
    queryFn: () => api.previewContacts(filters),
    enabled: !qualified || !!round,
    staleTime: 0,
    gcTime: 0,
  })
  const download = useMutation({
    mutationFn: () => api.exportContacts(filters),
    onSuccess(file) {
      const url = URL.createObjectURL(file)
      const link = document.createElement('a')
      link.href = url
      link.download = 'students-' + config.current_cycle + '-' + selection + (qualified ? '-round-' + round : '') + '.csv'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 1000)
      close()
    },
    onError(error) {
      if (error instanceof ApiError && error.endsSession) window.dispatchEvent(new Event('session-expired'))
    },
  })
  const counts = preview.data
  const unpublished = qualified && [preview.error, download.error].some(
    error => error instanceof ApiError && error.code === 'round_not_published',
  )
  return <Modal title="Export CSV" onClose={() => !download.isPending && close()}>
    <div className="form-stack" onChange={() => download.reset()}>
      <p>Export contacts for {config.current_cycle} across all pages. Only the filters below apply.</p>
      <label className="field">Selection
        <select disabled={download.isPending} value={selection} onChange={e => setSelection(e.target.value)}>
          <option value="accepted">Accepted · Final decision</option>
          <option value="qualified">Qualified · By round</option>
        </select>
      </label>
      {qualified && <label className="field">Round
        <select disabled={download.isPending || !rounds.length} value={round ?? ''} onChange={e => setRound(Number(e.target.value))}>
          {!rounds.length && <option value="">No rounds available</option>}
          {rounds.map(r => <option key={r.number} value={r.number}>{roundName(r.number)} · {r.status}</option>)}
        </select>
      </label>}
      <div className="export-filters">
        <label className="field">Domain
          <select disabled={download.isPending} value={domain} onChange={e => {setDomain(e.target.value); setSubdomain('')}}>
            <option value="">All domains</option>
            {domains.map(d => <option key={d.code} value={d.code}>{d.name}</option>)}
          </select>
        </label>
        <label className="field">Subdomain
          <select disabled={download.isPending} value={subdomain} onChange={e => setSubdomain(e.target.value)}>
            <option value="">All subdomains</option>
            {subs.map(s => <option key={s.code} value={s.code}>{s.name}</option>)}
          </select>
        </label>
      </div>
      {unpublished ? <div className="load-error" role="alert">
        {roundName(round)} results are unpublished. Publish them in Settings before exporting qualified students.
        <button className="btn" disabled={preview.isFetching} onClick={() => {
          download.reset()
          void preview.refetch()
        }}>Check again</button>
      </div> : preview.isError ? <div className="load-error" role="alert">{preview.error.message}
        <button className="btn" onClick={() => void preview.refetch()}>Retry</button></div> :
        <div className="export-preview" role="status">
          {!counts ? (qualified && !round ? 'No round to export.' : 'Counting students…') : <>
            <strong>{counts.rows ? counts.students + (counts.students === 1 ? ' student' : ' students') + ' · ' +
              counts.rows + (counts.rows === 1 ? ' CSV row' : ' CSV rows') : 'No matching students'}</strong>
            <small>Grouped by subdomain, with one row per student in each.</small>
            {counts.missing_profiles > 0 && <small>Missing profiles skipped: {counts.missing_profiles}</small>}
          </>}
        </div>}
      {download.isError && !unpublished && <p className="error" role="alert">{download.error.message}</p>}
      <div className="form-actions">
        <button className="btn" disabled={download.isPending} onClick={close}>Cancel</button>
        <button className="btn primary" disabled={unpublished || !counts?.rows || preview.isError || preview.isFetching || download.isPending}
          onClick={() => download.mutate()}><Download size={17}/>{download.isPending ? 'Preparing…' : 'Download CSV'}</button>
      </div>
    </div>
  </Modal>
}
