import { useCallback, useEffect, useRef, useState } from 'react'

const emptyTracking = { players: [], updates: [], unread: 0 }
const dateFormat = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' })

export function communityDate(value) {
  return dateFormat.format(new Date(value))
}

export function playerTrackingKey(playerId) {
  const match = /^([0-9]+)_[0-9]+_[0-9]{4}$/.exec(playerId)
  return match ? `source:${match[1]}` : `node:${playerId}`
}

function csrfToken() {
  return document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/)?.[1]
}

export async function communityRequest(path, { body, signal } = {}) {
  const options = { signal, credentials: 'same-origin' }
  if (body !== undefined) {
    if (!csrfToken()) await communityRequest('/account/', { signal })
    options.method = 'POST'
    options.headers = { 'Content-Type': 'application/json', 'X-CSRFToken': csrfToken() || '' }
    options.body = JSON.stringify(body)
  }
  const response = await fetch(`/api${path}`, options)
  const data = await response.json().catch(() => null)
  if (!response.ok || !data) {
    throw new Error(data?.error || (response.status === 403
      ? 'Refresh the page and try again.'
      : 'StatsCrazy is temporarily unavailable. Try again shortly.'))
  }
  return data
}

export function useCommunity() {
  const [user, setUser] = useState(null)
  const [tracking, setTracking] = useState(emptyTracking)
  const [trackingError, setTrackingError] = useState('')
  const [trackingReady, setTrackingReady] = useState(false)
  const [dialog, setDialog] = useState(null)
  const sequence = useRef(0)

  useEffect(() => {
    const controller = new AbortController()
    communityRequest('/account/', { signal: controller.signal })
      .then(data => setUser(current => current || data.user))
      .catch(() => {})
    return () => controller.abort()
  }, [])

  const loadTracking = useCallback(async () => {
    const requestId = ++sequence.current
    try {
      const result = await communityRequest('/tracking/')
      if (sequence.current === requestId) {
        setTracking(result)
        setTrackingReady(true)
        setTrackingError('')
      }
    } catch (error) {
      if (sequence.current === requestId) setTrackingError(error.message)
    }
  }, [])

  useEffect(() => {
    if (!user) return
    loadTracking()
    const timer = window.setInterval(loadTracking, 60_000)
    return () => {
      window.clearInterval(timer)
      sequence.current += 1
    }
  }, [loadTracking, user])

  async function authenticate(mode, body) {
    const data = await communityRequest(`/account/${mode}/`, { body })
    sequence.current += 1
    setTracking(emptyTracking)
    setTrackingReady(false)
    setTrackingError('')
    setUser(data.user)
    setDialog(null)
  }

  async function changeTracking(playerId, enabled) {
    await communityRequest('/tracking/set/', { body: { player_id: playerId, enabled } })
    await loadTracking()
  }

  async function markRead() {
    if (!tracking.updates.length) return
    await communityRequest('/tracking/read/', { body: { through: tracking.updates[0].id } })
    await loadTracking()
  }

  return {
    user, tracking, trackingReady, trackingError, dialog, setDialog,
    authenticate, changeTracking, markRead, loadTracking,
  }
}
