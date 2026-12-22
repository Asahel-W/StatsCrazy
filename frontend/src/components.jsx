import { CircleAlert, RefreshCw, Shield } from 'lucide-react'
import { useState } from 'react'
import { statusLabels } from './data'

const logoAliases = { LA: 'lar', WAS: 'wsh', WFT: 'wsh', JAC: 'jax', OAK: 'lv', SD: 'lac' }

export function TeamMark({ team, small = false }) {
  const code = team?.abbreviation?.toUpperCase()
  const logo = code && (logoAliases[code] || code.toLowerCase())
  const [loadedLogo, setLoadedLogo] = useState(null)
  const loaded = Boolean(logo && loadedLogo === logo)
  return (
    <span className={`team-mark ${small ? 'team-mark-small' : ''} ${loaded ? 'loaded' : ''}`} aria-hidden="true">
      <span className="team-abbreviation">{code || <Shield size={small ? 15 : 23} />}</span>
      {logo && (
        <img
          key={logo}
          src={`https://a.espncdn.com/i/teamlogos/nfl/500/${logo}.png`}
          alt=""
          loading="lazy"
          decoding="async"
          onLoad={() => setLoadedLogo(logo)}
          onError={() => setLoadedLogo(null)}
        />
      )}
    </span>
  )
}

export function GameStatus({ status }) {
  const style = ['FT', 'AOT'].includes(status) ? 'final' : /^Q[1-4]$|^HT$|^OT$/.test(status) ? 'live' : 'other'
  return <span className={`status status-${style}`}>{statusLabels[status] || status || 'Status unavailable'}</span>
}

export function LoadState({ result, noun, children }) {
  if (result.loading) {
    return <div className="empty loading" role="status"><RefreshCw size={20} /><span>Loading {noun}…</span></div>
  }
  if (result.error) {
    return (
      <div className="empty error-state" role="alert">
        <CircleAlert size={24} />
        <h3>Couldn’t load {noun}</h3>
        <p>{result.error}</p>
        <button className="button secondary" onClick={result.retry}>Try again</button>
      </div>
    )
  }
  return children
}

export function DataTable({ headers, rows, caption }) {
  return (
    <div className="table-wrap" tabIndex={0} role="region" aria-label={caption}>
      <table>
        <caption className="sr-only">{caption}</caption>
        <thead>
          <tr>{headers.map(({ title, short }) => <th key={title} scope="col">{short ? <abbr title={title}>{short}</abbr> : title}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map(({ id, cells }) => (
            <tr key={id}>
              <th scope="row">{cells[0]}</th>
              {cells.slice(1).map((value, index) => <td key={headers[index + 1].title}>{value}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
