import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, CalendarDays, ChevronDown, CircleDot, Clock3, MapPin } from 'lucide-react'
import { DataTable, GameStatus, LoadState, TeamMark } from './components'
import { gameDate, gameRound, gameSides, gameVenue, kickoffTime, number, playerName, playerSeason, queries, seasonLabels, statGroups, useGraphQL } from './data'
import { TrackPlayer } from './Community'

const historyPageSize = 24

export function GamePage({ id }) {
  const result = useGraphQL(queries.game, { id })
  const [tab, setTab] = useState('box')
  const game = result.data?.game
  return (
    <div className="detail">
      <a className="back-link" href="#games"><ArrowLeft size={17} /> Back to games</a>
      <LoadState result={result} noun="game">
        {game ? (
          <>
            <section className="game-banner" aria-label="Game score">
              <div className="game-banner-meta"><span>{[game.season, gameRound(game)].filter(Boolean).join(' · ')}</span><GameStatus status={game.status} /></div>
              <h1 className="sr-only">{gameSides(game).map(side => side?.node.name || 'Team TBD').join(' at ')}</h1>
              <div className="matchup">
                {gameSides(game).map((side, index) => (
                  <div className="matchup-team" key={side?.node.team_id || index}>
                    <TeamMark team={side?.node} />
                    <div><span className="side-label">{index === 0 ? 'Away' : 'Home'}</span><h2>{side?.node.name || 'Team TBD'}</h2></div>
                    <strong className="match-score">{number(side?.properties.score)}</strong>
                  </div>
                ))}
              </div>
              <div className="matchup-footer">
                <span><CalendarDays size={16} /> {gameDate(game)}</span>
                {kickoffTime(game) && <span><Clock3 size={16} /> {kickoffTime(game)}</span>}
                {gameVenue(game) && <span><MapPin size={16} /> {gameVenue(game)}</span>}
              </div>
            </section>
            <div className="detail-tabs" aria-label="Game sections">
              <button type="button" aria-pressed={tab === 'box'} onClick={() => setTab('box')}>Box score</button>
              <button type="button" aria-pressed={tab === 'plays'} onClick={() => setTab('plays')}>Play-by-play</button>
            </div>
            {tab === 'box' ? <BoxScore game={game} /> : <Plays id={id} />}
          </>
        ) : <div className="empty"><h2>Game not found</h2></div>}
      </LoadState>
    </div>
  )
}

function BoxScore({ game }) {
  const result = useGraphQL(queries.boxScore, { id: game.game_id, limit: 100, offset: 0 })
  const overflow = useGraphQL(queries.boxScore, { id: game.game_id, limit: 100, offset: 100 })
  const [groupIndex, setGroup] = useState(0)
  const group = statGroups[groupIndex]
  const stats = [...(result.data?.playerGameStats || []), ...(overflow.data?.playerGameStats || [])]
  const categories = gameSides(game).filter(Boolean)
  return (
    <section aria-labelledby="box-heading">
      <div className="section-heading section-heading-with-control">
        <h2 id="box-heading">Player box score</h2>
        <label className="inline-select"><span>Category</span><select aria-label="Category" value={groupIndex} onChange={event => setGroup(Number(event.target.value))}>
          {statGroups.map((item, index) => <option key={item.label} value={index}>{item.label}</option>)}
        </select><ChevronDown size={15} /></label>
      </div>
      <LoadState result={result} noun="box score">
        {stats.length ? (
          <div className="stats-grid">
            {categories.map(({ node: team }) => {
              const teamStats = stats.filter(record => record.forTeamTeam?.team_id === team.team_id)
              const available = group.stats.filter(([field]) => teamStats.some(record => record[field] != null))
              const rows = teamStats.filter(record => available.some(([field]) => record[field] != null))
              return (
                <section key={team.team_id} className="card stats-card">
                  <h3 className="table-title"><TeamMark team={team} small /> {team.name}</h3>
                  {available.length ? (
                    <DataTable
                      caption={`${team.name} ${group.label.toLowerCase()} statistics`}
                      headers={[{ title: 'Player' }, ...available.map(([, title, short]) => ({ title, short }))]}
                      rows={rows.map(record => ({
                        id: record.player_game_stats_id,
                        cells: [
                          record.playerHasGameStats
                            ? <a href={`#players/${record.playerHasGameStats.player_id}`}>{playerName(record.playerHasGameStats)}</a>
                            : 'Unknown player',
                          ...available.map(([field]) => number(record[field])),
                        ],
                      }))}
                    />
                  ) : <p className="no-data">No {group.label.toLowerCase()} stats available.</p>}
                </section>
              )
            })}
          </div>
        ) : <div className="empty"><h3>No box score available</h3><p>Player statistics haven’t been recorded for this game.</p></div>}
        {stats.length >= 100 && overflow.error && <button className="button secondary" onClick={overflow.retry}>Retry loading additional stats</button>}
      </LoadState>
    </section>
  )
}

function Plays({ id }) {
  const [page, setPage] = useState(0)
  const result = useGraphQL(queries.plays, { id, limit: historyPageSize + 1, offset: page * historyPageSize })
  const plays = result.data?.plays || []
  return (
    <section aria-labelledby="plays-heading">
      <div className="section-heading"><h2 id="plays-heading">Play-by-play</h2></div>
      <LoadState result={result} noun="plays">
        {plays.length ? (
          <>
            <ol className="card play-list">
              {plays.slice(0, historyPageSize).map(play => (
                <li key={play.play_id}>
                  <span className="play-clock">
                    {play.quarter ? `Q${play.quarter}` : '—'}
                    {play.clock_seconds_remaining != null && <span>{clock(play.clock_seconds_remaining)}</span>}
                  </span>
                  <div><strong>{play.play_type || 'Play'}</strong><p>{play.description}</p></div>
                  {play.nullified ? <span className="status status-other">No play</span> : play.yards_gained != null && <strong className="play-yards">{number(play.yards_gained)} yd</strong>}
                </li>
              ))}
            </ol>
            <div className="pagination">
              <button className="button secondary" disabled={page === 0} onClick={() => setPage(page - 1)}><ArrowLeft size={16} /> Previous plays</button>
              <button className="button secondary" disabled={plays.length <= historyPageSize} onClick={() => setPage(page + 1)}>Next plays <ArrowRight size={16} /></button>
            </div>
          </>
        ) : <div className="empty"><h3>No plays available</h3><p>Play-by-play hasn’t been recorded for this game.</p></div>}
      </LoadState>
    </section>
  )
}

function clock(seconds) {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, '0')}`
}

export function PlayerPage({ id, community }) {
  const result = useGraphQL(queries.player, { id })
  const player = result.data?.player

  useEffect(() => {
    if (player) document.title = `${playerName(player)} · StatsCrazy`
  }, [player])

  return (
    <div className="detail">
      <a className="back-link" href="#players"><ArrowLeft size={17} /> Back to players</a>
      <LoadState result={result} noun="player">
        {player ? <PlayerStats player={player} community={community} /> : <div className="empty"><h2>Player not found</h2></div>}
      </LoadState>
    </div>
  )
}

function PlayerStats({ player, community }) {
  const team = player.memberOfRoster[0]?.ownedByTeam
  const season = playerSeason(player)
  const periods = Object.keys(seasonLabels).filter(period =>
    player.hasSeasonStatsPlayerseasonstats.some(stat => stat.season_type === period)
    || player.hasGameStatsPlayergamestats.some(stat => stat.season_type === period))
  const [selected, setPeriod] = useState(periods[0])
  const summary = player.hasSeasonStatsPlayerseasonstats.find(stat => stat.season_type === selected)
  const logs = player.hasGameStatsPlayergamestats.filter(stat => stat.season_type === selected)
  const categories = statGroups.map(group => ({
    ...group,
    stats: group.stats.filter(([field]) => summary?.[field] != null),
  })).filter(group => group.stats.length)
  const logMetrics = [
    ['passing_yards', 'Pass yards'], ['passing_touchdowns', 'Pass TD'], ['rushing_yards', 'Rush yards'],
    ['rushing_touchdowns', 'Rush TD'], ['receptions', 'Receptions'], ['receiving_yards', 'Rec yards'],
    ['receiving_touchdowns', 'Rec TD'], ['solo_tackles', 'Solo tackles'], ['sacks', 'Sacks'],
    ['defensive_interceptions', 'Defensive INT'], ['field_goals_made', 'FG made'],
    ['extra_points_made', 'XP made'],
  ].filter(([field]) => logs.some(stat => stat[field] != null))

  return (
    <>
      <section className="player-banner">
        <TeamMark team={team} />
        <div>
          <div className="player-banner-meta">
            {[team?.name, season && `${season} season`].filter(Boolean).join(' · ')}
          </div>
          <h1>{playerName(player)}</h1>
          <span>{[player.player_number && `#${player.player_number}`, player.position].filter(Boolean).join(' · ')}</span>
        </div>
        <TrackPlayer playerId={player.player_id} community={community} />
      </section>
      <section aria-labelledby="season-heading">
        <div className="section-heading section-heading-with-control">
          <h2 id="season-heading">Season totals</h2>
          {!!periods.length && <label className="inline-select"><span>Season type</span>
            <select aria-label="Season type" value={selected} onChange={event => setPeriod(event.target.value)}>
              {periods.map(period => <option key={period} value={period}>{seasonLabels[period]}</option>)}
            </select><ChevronDown size={15} />
          </label>}
        </div>
        {summary ? (
          <>
            <dl className="quick-stats">
              <div><dt>Games played</dt><dd>{number(summary.games_played)}</dd></div>
              <div><dt>Games started</dt><dd>{number(summary.games_started)}</dd></div>
            </dl>
            {!!categories.length && <div className="player-stat-grid">
              {categories.map(group => <section className="card metrics-card" key={group.label}>
                <h3>{group.label}</h3>
                <dl>{group.stats.map(([field, label]) => <div key={field}><dt>{label}</dt><dd>{number(summary[field])}</dd></div>)}</dl>
              </section>)}
            </div>}
          </>
        ) : <div className="empty"><CircleDot size={23} /><h3>No season totals available</h3></div>}
      </section>
      <section aria-labelledby="games-heading">
        <div className="section-heading"><h2 id="games-heading">Game log</h2></div>
        {logs.length ? (
          <div className="card stats-card">
            <DataTable
              caption="Player game log"
              headers={[{ title: 'Game' }, { title: 'Date' }, ...logMetrics.map(([, title]) => ({ title }))]}
              rows={logs.map(stat => {
                const game = stat.forGameGame
                const opponent = game?.teamPlayedInEdges.find(edge => edge.node.team_id !== stat.forTeamTeam?.team_id)
                const label = opponent ? `${opponent.properties.side === 'home' ? 'at' : 'vs'} ${opponent.node.name}` : 'Game'
                return {
                  id: stat.player_game_stats_id,
                  cells: [
                    game ? <a href={`#games/${game.game_id}`}>{label}</a> : label,
                    game ? gameDate(game) : '—',
                    ...logMetrics.map(([field]) => number(stat[field])),
                  ],
                }
              })}
            />
          </div>
        ) : <div className="empty"><h3>No game log available</h3></div>}
      </section>
    </>
  )
}
