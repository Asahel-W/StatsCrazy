import { useEffect, useState } from 'react'

const teamFields = 'team_id name abbreviation'
const playerFields = 'player_id first_name last_name player_number position'
const gameFields = `
  game_id season week season_type status date kickoff location stadium
  teamPlayedInEdges(limit: 4) {
    node { ${teamFields} }
    properties { side score }
  }
`

export const statGroups = [
  {
    label: 'Passing',
    stats: [
      ['passing_attempts', 'Attempts', 'ATT'],
      ['passing_completions', 'Completions', 'CMP'],
      ['passing_yards', 'Passing yards', 'YDS'],
      ['passing_touchdowns', 'Passing touchdowns', 'TD'],
      ['interceptions_thrown', 'Interceptions thrown', 'INT'],
      ['sacks_taken', 'Sacks taken', 'SACK'],
    ],
  },
  {
    label: 'Rushing',
    stats: [
      ['rushing_attempts', 'Carries', 'CAR'],
      ['rushing_yards', 'Rushing yards', 'YDS'],
      ['rushing_touchdowns', 'Rushing touchdowns', 'TD'],
      ['fumbles', 'Fumbles', 'FUM'],
      ['fumbles_lost', 'Fumbles lost', 'LOST'],
    ],
  },
  {
    label: 'Receiving',
    stats: [
      ['targets', 'Targets', 'TGT'],
      ['receptions', 'Receptions', 'REC'],
      ['receiving_yards', 'Receiving yards', 'YDS'],
      ['receiving_touchdowns', 'Receiving touchdowns', 'TD'],
    ],
  },
  {
    label: 'Defense',
    stats: [
      ['solo_tackles', 'Solo tackles', 'SOLO'],
      ['assisted_tackles', 'Assisted tackles', 'AST'],
      ['sacks', 'Sacks', 'SACK'],
      ['defensive_interceptions', 'Defensive interceptions', 'INT'],
      ['forced_fumbles', 'Forced fumbles', 'FF'],
      ['fumble_recoveries', 'Fumble recoveries', 'FR'],
      ['defensive_touchdowns', 'Defensive touchdowns', 'TD'],
    ],
  },
  {
    label: 'Kicking',
    stats: [
      ['field_goals_made', 'Field goals made', 'FGM'],
      ['field_goals_attempted', 'Field goals attempted', 'FGA'],
      ['extra_points_made', 'Extra points made', 'XPM'],
      ['extra_points_attempted', 'Extra points attempted', 'XPA'],
    ],
  },
]
const statFields = statGroups.flatMap(group => group.stats.map(([field]) => field)).join(' ')
const rosterFields = `memberOfRoster(limit: 3) { year ownedByTeam { ${teamFields} } }`
const statPostFields = `
  id topic label headline detail occurredAt publishedAt publicationDate seasonTotal season
  references { kind id label }
`

export const queries = {
  statsSeasons: 'query StatsSeasons { statsSeasons }',
  statsHistorySeasons: 'query StatsHistorySeasons { statsHistorySeasons }',
  statsHistory: `query StatsHistory($season: Int, $topic: StatTopic, $limit: Int!, $offset: Int!) {
    statsHistory(season: $season, topic: $topic, limit: $limit, offset: $offset) { ${statPostFields} }
  }`,
  statsFeed: `query StatsFeed($season: Int, $topic: StatTopic) {
    statsFeed(season: $season, topic: $topic, limit: 30) { ${statPostFields} }
  }`,
  filters: `query Filters { teams(limit: 60) { ${teamFields} } seasons(limit: 25) { year } }`,
  games: `query Games($team: String, $location: String, $date: Date, $limit: Int!, $offset: Int!) {
    games(team_id: $team, location: $location, date: $date, limit: $limit, offset: $offset) { ${gameFields} }
  }`,
  players: `query Players($name: String, $team: String, $season: Int, $limit: Int!, $offset: Int!) {
    players(name: $name, team_id: $team, season: $season, limit: $limit, offset: $offset) {
      ${playerFields} ${rosterFields}
    }
  }`,
  game: `query Game($id: String!) { game(game_id: $id) { ${gameFields} } }`,
  boxScore: `query BoxScore($id: String!, $limit: Int!, $offset: Int!) {
    playerGameStats(game_id: $id, limit: $limit, offset: $offset) {
      player_game_stats_id
      ${statFields}
      playerHasGameStats { ${playerFields} }
      forTeamTeam { ${teamFields} }
    }
  }`,
  plays: `query Plays($id: String!, $limit: Int!, $offset: Int!) {
    plays(game_id: $id, limit: $limit, offset: $offset) {
      play_id play_type quarter clock_seconds_remaining description yards_gained nullified touchdown
    }
  }`,
  player: `query Player($id: String!) {
    player(player_id: $id) {
      ${playerFields} ${rosterFields}
      hasSeasonStatsPlayerseasonstats(limit: 10) {
        season season_type games_played games_started ${statFields}
      }
      hasGameStatsPlayergamestats(limit: 60) {
        player_game_stats_id season_type week ${statFields}
        forTeamTeam { ${teamFields} }
        forGameGame { ${gameFields} }
      }
    }
  }`,
}

export function useGraphQL(query, variables = {}, { refreshInterval, enabled = true } = {}) {
  const argumentsKey = JSON.stringify(variables)
  const requestKey = JSON.stringify([query, argumentsKey])
  const [result, setResult] = useState(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    if (!enabled) return
    const controller = new AbortController()
    const load = async () => {
      try {
        const response = await fetch(import.meta.env.VITE_GRAPHQL_URL || '/graphql/', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
          body: JSON.stringify({ query, variables: JSON.parse(argumentsKey) }),
          signal: controller.signal,
        })
        if (!response.ok) throw new Error(`The stats API returned HTTP ${response.status}.`)
        const payload = await response.json()
        if (payload.errors?.length) throw new Error(payload.errors[0].message)
        if (!controller.signal.aborted) setResult({ requestKey, attempt, data: payload.data })
      } catch (error) {
        if (!controller.signal.aborted) setResult({ requestKey, attempt, error: error.message })
      }
    }
    load()
    const timer = refreshInterval ? window.setInterval(() => {
      if (document.visibilityState === 'visible') load()
    }, refreshInterval) : null
    return () => {
      controller.abort()
      if (timer !== null) window.clearInterval(timer)
    }
  }, [query, argumentsKey, requestKey, attempt, refreshInterval, enabled])

  const current = result?.requestKey === requestKey && result.attempt === attempt
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: !current,
    retry: () => setAttempt(value => value + 1),
  }
}

const matchup = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', weekday: 'short', month: 'short', day: 'numeric', year: 'numeric',
})
const toKickoff = new Intl.DateTimeFormat('en-US', {
  timeZone: 'America/New_York', hour: 'numeric', minute: '2-digit', timeZoneName: 'short',
})
const numberFormat = new Intl.NumberFormat('en-US')

export function gameDate(game) {
  const value = game.kickoff || (game.date && `${game.date}T12:00:00Z`)
  return value ? matchup.format(new Date(value)) : 'Date unavailable'
}

export function kickoffTime(game) {
  return game.kickoff ? toKickoff.format(new Date(game.kickoff)) : null
}

export function gameVenue(game) {
  return [game.stadium, game.location].filter(Boolean).join(' · ')
}

export function gameSides(game) {
  const edges = game.teamPlayedInEdges
  const unspecified = edges.filter(edge => !['home', 'away'].includes(edge.properties.side))
  const away = edges.find(edge => edge.properties.side === 'away') || unspecified[0]
  const home = edges.find(edge => edge.properties.side === 'home') || unspecified.find(edge => edge !== away)
  return [away, home]
}

export const seasonLabels = { REG: 'Regular season', PRE: 'Preseason', POST: 'Postseason' }
export const statusLabels = {
  FT: 'Final', AOT: 'Final / OT', NS: 'Scheduled', CANC: 'Canceled', PST: 'Postponed',
  Q1: '1st quarter', Q2: '2nd quarter', Q3: '3rd quarter', Q4: '4th quarter', HT: 'Halftime', OT: 'Overtime',
}

export function gameRound(game) {
  return game.season_type === 'REG' && game.week ? `Week ${game.week}` : seasonLabels[game.season_type]
}

export function playerName(player) {
  return [player?.first_name, player?.last_name].filter(Boolean).join(' ') || 'Unknown player'
}

export function playerSeason(player) {
  return player.memberOfRoster[0]?.year?.slice(0, 4)
}

export function number(value) {
  return value == null ? '—' : numberFormat.format(value)
}
