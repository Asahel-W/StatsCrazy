import { useState } from 'react'
import { CalendarDays, ChartNoAxesColumn, Check, ChevronDown, ChevronLeft, ChevronRight, Copy, UserRound } from 'lucide-react'
import { LoadState } from './components'
import { Comments } from './Community'
import { queries, useGraphQL } from './data'

const INITIAL_POSTS = 8
const topics = [
  { value: null, label: 'All' },
  { value: 'OFFENSE', label: 'Offense' },
  { value: 'DEFENSE', label: 'Defense' },
]
const dateFormat = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', month: 'short', day: 'numeric', year: 'numeric',
})

export default function StatsFeed({ selection, onSelectionChange, community }) {
  return <FeedView key={selection.view} selection={selection} onSelectionChange={onSelectionChange} community={community} />
}

function FeedView({ selection, onSelectionChange, community }) {
  const { view, season, topic } = selection
  const daily = view === 'daily'
  const [page, setPage] = useState(0)
  const [visiblePosts, setVisiblePosts] = useState(INITIAL_POSTS)
  const seasons = useGraphQL(daily ? queries.statsHistorySeasons : queries.statsSeasons, {}, { refreshInterval: 300_000 })
  const feed = useGraphQL(
    daily ? queries.statsHistory : queries.statsFeed,
    daily ? { season, topic, limit: INITIAL_POSTS + 1, offset: page * INITIAL_POSTS } : { season, topic },
    { refreshInterval: 300_000 },
  )
  const yearOptions = seasons.data?.[daily ? 'statsHistorySeasons' : 'statsSeasons'] || []
  const posts = feed.data?.[daily ? 'statsHistory' : 'statsFeed'] || []

  function changeFilter(update) {
    onSelectionChange({ ...selection, ...update })
    setPage(0)
    setVisiblePosts(INITIAL_POSTS)
  }

  return (
    <div className="stats-page">
      <header className="stats-heading">
        <h1>Stats feed</h1>
        <p>Daily NFL stats drawn from play-by-play connections.</p>
      </header>
      <div className="detail-tabs stats-view-tabs" aria-label="Stats feed view">
        <button type="button" aria-pressed={daily} onClick={() => changeFilter({ view: 'daily', season: null })}>Daily posts</button>
        <button type="button" aria-pressed={!daily} onClick={() => changeFilter({ view: 'explore', season: null })}>Explore stats</button>
      </div>
      <div className="stats-feed-layout">
        <section className="stats-timeline" aria-label="NFL stat posts">
          <LoadState result={feed} noun="stat posts">
            {posts.length ? (
              <>
                <div className="stats-posts">
                  {posts.slice(0, daily ? INITIAL_POSTS : visiblePosts).map(item => (
                    <StatPost key={item.id} item={item} community={community} published={daily} />
                  ))}
                </div>
                {daily && (page > 0 || posts.length > INITIAL_POSTS) && (
                  <div className="pagination" aria-label="Daily stats pages">
                    <button type="button" className="button secondary" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={16} /> Newer posts</button>
                    <button type="button" className="button secondary" disabled={posts.length <= INITIAL_POSTS} onClick={() => setPage(page + 1)}>Older posts <ChevronRight size={16} /></button>
                  </div>
                )}
                {!daily && visiblePosts < posts.length && (
                  <div className="stats-load-more">
                    <button type="button" className="button secondary" onClick={() => setVisiblePosts(count => count + INITIAL_POSTS)}>
                      Show more stats <ChevronDown size={16} />
                    </button>
                  </div>
                )}
              </>
            ) : (
              <div className="empty"><ChartNoAxesColumn size={26} /><h2>{daily ? 'No daily posts for this selection' : 'No stats for this selection'}</h2><p>Choose a different season or topic.</p></div>
            )}
          </LoadState>
        </section>
        <aside className="stats-sidebar" aria-label="Stats feed settings and sources">
          <div className="card feed-filters">
            <h2>Filters</h2>
            <label className="filter">
              <span>Season</span>
              <span className="input-shell">
                <CalendarDays size={17} />
                <select
                  value={season ?? (daily ? '' : yearOptions[0] ?? '')}
                  onChange={event => changeFilter({ season: event.target.value ? Number(event.target.value) : null })}
                >
                  {daily && <option value="">All seasons</option>}
                  {!daily && !yearOptions.length && <option value="">Latest available</option>}
                  {yearOptions.map(year => <option value={year} key={year}>{year}</option>)}
                </select>
                <ChevronDown className="select-arrow" size={15} />
              </span>
            </label>
            <div className="feed-topic-filter" role="group" aria-label="Topic">
              {topics.map(item => (
                <button
                  key={item.label}
                  type="button"
                  aria-pressed={item.value === topic}
                  onClick={() => changeFilter({ topic: item.value })}
                >
                  {item.label}
                </button>
              ))}
            </div>
          </div>
          <div className="card feed-method">
            <h2>{daily ? 'Daily publishing' : 'How stats are counted'}</h2>
            <p>{daily
              ? 'One new stat per Phoenix calendar day. Each post keeps the stat and its sources as they appeared when published.'
              : 'These stats use linked plays from completed regular-season and playoff games.'}</p>
          </div>
        </aside>
      </div>
    </div>
  )
}

function StatPost({ item, community, published }) {
  const [copyStatus, setCopyStatus] = useState('')
  const occurred = new Date(item.occurredAt)
  const date = dateFormat.format(occurred)
  const sourceDate = item.seasonTotal ? `Through ${date}` : date
  const publishedDate = item.publicationDate && dateFormat.format(new Date(`${item.publicationDate}T12:00:00Z`))

  function hrefFor(reference) {
    return `#${reference.kind === 'GAME' ? 'games' : 'players'}/${reference.id}`
  }

  async function copyStat() {
    const evidence = item.references
      .filter(reference => reference.kind === 'GAME')
      .map(reference => `${reference.label} ${new URL(hrefFor(reference), window.location.href).href}`)
      .join('\n')
    try {
      await navigator.clipboard.writeText([item.headline, item.detail, evidence].filter(Boolean).join('\n'))
      setCopyStatus('Copied')
    } catch {
      setCopyStatus('Clipboard unavailable')
    }
  }

  return (
    <article className={`stat-post stat-post-${item.topic.toLowerCase()}`}>
      <span className="stat-avatar" aria-hidden="true"><ChartNoAxesColumn size={21} /></span>
      <div className="stat-post-content">
        <header className="stat-post-meta">
          <strong>StatsCrazy</strong><span aria-hidden="true">·</span>
          <time dateTime={item.publishedAt || item.occurredAt}>{publishedDate || sourceDate}</time>
        </header>
        <span className="stat-post-label">{item.label}</span>
        {publishedDate && <span className="stat-source-date">{item.seasonTotal ? sourceDate : `Game on ${sourceDate}`}</span>}
        <h2>{item.headline}</h2>
        {item.detail && <p>{item.detail}</p>}
        <div className="stat-post-actions">
          <div className="stat-references" aria-label="Related games and players">
            {item.references.map(reference => (
              <a key={`${reference.kind}-${reference.id}`} href={hrefFor(reference)}>
                {reference.kind === 'GAME' ? <CalendarDays size={15} /> : <UserRound size={15} />}
                {reference.label}
              </a>
            ))}
          </div>
          <button type="button" className="stat-copy" onClick={copyStat} aria-label="Copy stat" title="Copy stat">
            {copyStatus === 'Copied' ? <Check size={17} /> : <Copy size={17} />}
          </button>
          <span className="sr-only" role="status">{copyStatus}</span>
        </div>
        {published && <Comments statId={item.id} community={community} />}
      </div>
    </article>
  )
}
