import { useEffect, useState } from 'react'
import { CalendarDays, ChartNoAxesColumn, ChevronDown, ChevronLeft, ChevronRight, MapPin, Search, Shield, UserRound, X } from 'lucide-react'
import { GamePage, PlayerPage } from './Details'
import StatsFeed from './StatsFeed'
import { AccountButton, AccountDialog } from './Community'
import { useCommunity } from './account-api'
import { GameStatus, LoadState, TeamMark } from './components'
import { gameDate, gameSides, gameVenue, number, playerName, playerSeason, queries, useGraphQL } from './data'

const PAGE_SIZE = 9
const emptyGame = { team: '', location: '', date: '' }
const emptyPlayer = { name: '', team: '', season: '' }

function currentRoute() {
  const [section, id] = window.location.hash.slice(1).split('/')
  return { section: ['players', 'stats'].includes(section) ? section : 'games', id }
}

export default function App() {
  const [route, setRoute] = useState(currentRoute)
  const [gameSearch, setGameSearch] = useState(emptyGame)
  const [playerSearch, setPlayerSearch] = useState(emptyPlayer)
  const [statsSelection, setStatsSelection] = useState({ view: 'daily', season: null, topic: null })
  const browsing = route.section !== 'stats' && !route.id
  const { data: reference } = useGraphQL(queries.filters, {}, { enabled: browsing })
  const community = useCommunity()

  useEffect(() => {
    const onRouteChange = () => setRoute(currentRoute())
    window.addEventListener('hashchange', onRouteChange)
    return () => window.removeEventListener('hashchange', onRouteChange)
  }, [])

  useEffect(() => {
    window.scrollTo(0, 0)
    const titles = { games: 'NFL Games', players: 'NFL Players', stats: 'NFL Stats Feed' }
    document.title = `${titles[route.section]} · StatsCrazy`
  }, [route.section, route.id])

  const players = route.section === 'players'
  return (
    <>
      <a className="skip" href="#main" onClick={event => {
        event.preventDefault()
        document.getElementById('main')?.focus()
      }}>Skip to content</a>
      <header className="site-header">
        <div className="wrap header-row">
          <a className="wordmark" href="#games">
            <span className="brand-icon" aria-hidden="true"><Shield size={22} strokeWidth={2.3} /></span>
            <span>Stats<span className="brand-accent">Crazy</span></span>
          </a>
          <nav aria-label="Main navigation" className="nav">
            <a href="#games" aria-current={route.section === 'games' ? 'page' : undefined}><CalendarDays size={16} /> Games</a>
            <a href="#players" aria-current={players ? 'page' : undefined}><UserRound size={16} /> Players</a>
            <a href="#stats" aria-current={route.section === 'stats' ? 'page' : undefined}><ChartNoAxesColumn size={16} /> Stats</a>
          </nav>
          <AccountButton community={community} />
        </div>
      </header>
      <AccountDialog community={community} />
      <main id="main" className="wrap" tabIndex={-1}>
        {route.section === 'stats' ? <StatsFeed selection={statsSelection} onSelectionChange={setStatsSelection} community={community} /> : route.id ? (
          players ? <PlayerPage key={route.id} id={route.id} community={community} /> : <GamePage key={route.id} id={route.id} />
        ) : (
          <Browse
            key={route.section}
            players={players}
            search={players ? playerSearch : gameSearch}
            onSearch={players ? setPlayerSearch : setGameSearch}
            teams={reference?.teams || []}
            seasons={reference?.seasons || []}
          />
        )}
      </main>
      <footer className="site-footer wrap">
        <span>StatsCrazy</span>
        <a href="https://www.pexels.com/photo/nfl-stadium-field-full-with-crowd-watching-the-game-during-daytime-128457/" target="_blank" rel="noreferrer">Stadium photo by Robert Hernandez Villalta</a>
      </footer>
    </>
  )
}

function Browse({ players, search, onSearch, teams, seasons }) {
  const [draft, setDraft] = useState(search)
  const [page, setPage] = useState(0)
  const empty = players ? emptyPlayer : emptyGame
  const type = players ? 'players' : 'games'
  const applied = Object.values(search).some(Boolean)
  const variables = players
    ? { name: search.name || null, team: search.team || null, season: search.season ? Number(search.season) : null }
    : { team: search.team || null, location: search.location || null, date: search.date || null }
  const result = useGraphQL(queries[type], { ...variables, limit: PAGE_SIZE + 1, offset: page * PAGE_SIZE })
  const rows = result.data?.[type] || []
  const heading = applied ? 'Search results' : players ? 'Browse players' : 'Recent games'

  function setField(name, value) {
    setDraft(form => ({ ...form, [name]: value }))
  }

  function submit(event) {
    event.preventDefault()
    setPage(0)
    onSearch(Object.fromEntries(Object.entries(draft).map(([key, value]) => [key, value.trim()])))
  }

  function clear() {
    setDraft(empty)
    setPage(0)
    onSearch(empty)
  }

  return (
    <>
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-content">
          <h1 id="hero-title">{players ? 'NFL PLAYER' : 'NFL STATS'} <span>{players ? 'DIRECTORY' : 'EXPLORER'}</span></h1>
          <p>{players ? 'Find NFL players and explore season totals and game logs.' : 'Explore NFL scores, player box scores, and play-by-play.'}</p>
        </div>
      </section>
      <form className="search-panel" onSubmit={submit} aria-label={players ? 'Find NFL players' : 'Find NFL games'}>
        <div className="search-fields">
          {players && (
            <label className="filter">
              <span>Player name</span>
              <span className="input-shell"><Search size={17} />
                <input type="search" value={draft.name} onChange={event => setField('name', event.target.value)} placeholder="e.g. Patrick Mahomes" />
              </span>
            </label>
          )}
          <label className="filter">
            <span>Team</span>
            <span className="input-shell"><Shield size={17} />
              <select value={draft.team} onChange={event => setField('team', event.target.value)}>
                <option value="">All teams</option>
                {teams.map(team => <option key={team.team_id} value={team.team_id}>{team.name}</option>)}
              </select>
              <ChevronDown className="select-arrow" size={15} />
            </span>
          </label>
          {players ? (
            <label className="filter">
              <span>Season</span>
              <span className="input-shell"><CalendarDays size={17} />
                <select value={draft.season} onChange={event => setField('season', event.target.value)}>
                  <option value="">All seasons</option>
                  {seasons.map(season => <option key={season.year} value={season.year}>{season.year}</option>)}
                </select>
                <ChevronDown className="select-arrow" size={15} />
              </span>
            </label>
          ) : (
            <>
              <label className="filter">
                <span>Location</span>
                <span className="input-shell"><MapPin size={17} />
                  <input type="search" value={draft.location} onChange={event => setField('location', event.target.value)} placeholder="City or stadium" />
                </span>
              </label>
              <label className="filter">
                <span>Game date <small>ET</small></span>
                <span className="input-shell date-shell">
                  <input type="date" value={draft.date} onChange={event => setField('date', event.target.value)} />
                </span>
              </label>
            </>
          )}
          <button className="button primary search-submit" type="submit"><Search size={17} /> Search {type}</button>
        </div>
      </form>
      <section className="results" aria-labelledby="results-heading">
        <div className="section-heading">
          <h2 id="results-heading">{heading}</h2>
          {applied && <button className="button text-button" onClick={clear}><X size={15} /> Clear filters</button>}
        </div>
        <LoadState result={result} noun={type}>
          {rows.length ? (
            <>
              <div className={`results-grid ${players ? 'player-grid' : ''}`}>
                {rows.slice(0, PAGE_SIZE).map(item => players
                  ? <PlayerCard key={item.player_id} player={item} />
                  : <GameCard key={item.game_id} game={item} />)}
              </div>
              {(page > 0 || rows.length > PAGE_SIZE) && (
                <div className="pagination" aria-label="Search results pagination">
                  <button className="button secondary" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft size={17} /> Previous</button>
                  <span>Page {page + 1}</span>
                  <button className="button secondary" disabled={rows.length <= PAGE_SIZE} onClick={() => setPage(page + 1)}>Next <ChevronRight size={17} /></button>
                </div>
              )}
            </>
          ) : (
            <div className="empty"><Search size={27} /><h3>No {type} found</h3><p>Try a different search or clear the filters.</p></div>
          )}
        </LoadState>
      </section>
    </>
  )
}

function GameCard({ game }) {
  const sides = gameSides(game)
  const complete = ['FT', 'AOT'].includes(game.status)
  const venue = gameVenue(game)
  return (
    <a className="game-card card" href={`#games/${game.game_id}`} aria-label={`View game: ${sides.map(side => side?.node.name).filter(Boolean).join(' at ')} on ${gameDate(game)}`}>
      <div className="card-top"><span>{gameDate(game)}</span><GameStatus status={game.status} /></div>
      <div className="score-lines">
        {sides.map((side, index) => {
          const other = sides[1 - index]
          const winner = complete && side?.properties.score != null && other?.properties.score != null && side.properties.score > other.properties.score
          return (
            <div key={side?.node.team_id || index} className="score-line">
              <TeamMark team={side?.node} />
              <span className={winner ? 'winner team-name' : 'team-name'}>{side?.node.name || 'Team TBD'}</span>
              <span className={winner ? 'winner score' : 'score'}>{number(side?.properties.score)}</span>
            </div>
          )
        })}
      </div>
      <div className="card-bottom">
        <span className="venue-label"><MapPin size={15} /> <span title={venue}>{venue || 'Venue unavailable'}</span></span>
        <ChevronRight size={19} className="card-arrow" />
      </div>
    </a>
  )
}

function PlayerCard({ player }) {
  const team = player.memberOfRoster[0]?.ownedByTeam
  const season = playerSeason(player)
  const initials = [player.first_name, player.last_name].map(part => part?.[0]).join('')
  return (
    <a className="player-card card" href={`#players/${player.player_id}`}>
      <div className="player-card-top">
        <span className="player-avatar">{initials || <UserRound size={24} />}</span>
        <div className="player-card-name"><h3>{playerName(player)}</h3><span>{player.position || 'Position unavailable'}</span></div>
        <ChevronRight size={19} className="card-arrow" />
      </div>
      <div className="card-bottom">
        <span className="venue-label"><TeamMark team={team} small /> <span>{team?.name || 'Team unavailable'}</span></span>
        {season && <span className="season-year">{season}</span>}
      </div>
    </a>
  )
}
