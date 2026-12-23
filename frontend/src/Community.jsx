import { useCallback, useEffect, useRef, useState } from 'react'
import { Bell, BellRing, MessageCircle, UserRound, X } from 'lucide-react'
import { communityDate, communityRequest, playerTrackingKey } from './account-api'

export function AccountButton({ community }) {
  const { user, tracking, setDialog } = community
  return (
    <button type="button" className="button secondary account-button" onClick={() => setDialog(user ? 'profile' : 'sign-in')}>
      {user ? <Bell size={16} /> : <UserRound size={16} />}
      {user ? 'Account' : 'Sign in'}
      {tracking.unread > 0 && <span className="update-count" aria-label={`${tracking.unread} unread updates`}>{tracking.unread}</span>}
    </button>
  )
}

export function AccountDialog({ community }) {
  const { dialog, setDialog, user } = community
  const element = useRef(null)
  useEffect(() => {
    const modal = element.current
    if (dialog && !modal.open) modal.showModal()
    if (!dialog && modal.open) modal.close()
  }, [dialog])

  const title = user ? 'Your account' : dialog === 'create' ? 'Create account' : 'Sign in'
  return (
    <dialog ref={element} className="account-dialog" aria-labelledby="account-title" onClose={() => setDialog(null)}>
      <div className="account-heading">
        <h2 id="account-title">{title}</h2>
        <button type="button" className="account-close" aria-label="Close account dialog" onClick={() => setDialog(null)}><X size={20} /></button>
      </div>
      {dialog && (user ? <AccountProfile community={community} /> : <AccountForm key={dialog} mode={dialog} community={community} />)}
    </dialog>
  )
}

function AccountForm({ mode, community }) {
  const create = mode === 'create'
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function submit(event) {
    event.preventDefault()
    setPending(true)
    setError('')
    try {
      await community.authenticate(mode, Object.fromEntries(new FormData(event.currentTarget)))
    } catch (failure) {
      setError(failure.message)
      setPending(false)
    }
  }

  return (
    <>
      {create && <p className="community-muted">Comment on daily stats and get updates on the players you track.</p>}
      <form className="community-form" onSubmit={submit}>
        <label>Username<input name="username" autoComplete="username" maxLength={150} required /></label>
        <label>Password<input name="password" type="password" autoComplete={create ? 'new-password' : 'current-password'} maxLength={256} required /></label>
        {create && <label>Confirm password<input name="password_confirmation" type="password" autoComplete="new-password" maxLength={256} required /></label>}
        {error && <p className="community-error" role="alert">{error}</p>}
        <button className="button primary" disabled={pending}>{create ? 'Create account' : 'Sign in'}</button>
      </form>
      <button className="button text-button account-switch" type="button" disabled={pending}
        onClick={() => community.setDialog(create ? 'sign-in' : 'create')}>
        {create ? 'Already have an account? Sign in' : 'Create account'}
      </button>
    </>
  )
}

function AccountProfile({ community }) {
  const { user, tracking, trackingReady, trackingError, loadTracking, setDialog } = community
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')

  async function act(action) {
    setPending(true)
    setError('')
    try {
      await action()
    } catch (failure) {
      setError(failure.message)
    } finally {
      setPending(false)
    }
  }

  return (
    <>
      <div className="account-identity">
        <strong>{user.username}</strong>
        <button className="button secondary" type="button" disabled={pending}
          onClick={() => act(() => community.authenticate('sign-out', {}))}>Sign out</button>
      </div>
      {error && <p className="community-error" role="alert">{error}</p>}
      {trackingError && <p className="community-error" role="alert">{trackingError}{' '}
        <button type="button" className="button text-button" onClick={loadTracking}>Retry</button>
      </p>}
      {!trackingReady && !trackingError && <p className="community-muted" role="status">Loading your tracked players…</p>}
      {trackingReady && (
        <>
          <section className="account-section">
            <h3>Tracked players</h3>
            {tracking.players.length ? (
              <ul className="account-list">
                {tracking.players.map(player => (
                  <li key={player.player_key}>
                    <a href={`#players/${player.player_id}`} onClick={() => setDialog(null)}>{player.name}</a>
                    <button type="button" className="button text-button" disabled={pending}
                      aria-label={`Untrack ${player.name}`}
                      onClick={() => act(() => community.changeTracking(player.player_id, false))}>Untrack</button>
                  </li>
                ))}
              </ul>
            ) : <p className="community-muted">Open a player’s profile and choose Track player.</p>}
          </section>
          <section className="account-section">
            <div className="account-section-heading">
              <h3>Player updates</h3>
              {tracking.unread > 0 && <button className="button text-button" type="button" disabled={pending}
                onClick={() => act(community.markRead)}>Mark all read</button>}
            </div>
            {tracking.updates.length ? (
              <ul className="account-list">
                {tracking.updates.map(update => (
                  <li key={update.id}>
                    <div>
                      <a href={`#players/${update.player_id}`} onClick={() => setDialog(null)}>{update.name}</a>
                      <p className="community-muted">Stats updated · <time dateTime={update.created_at}>{communityDate(update.created_at)}</time></p>
                    </div>
                    {!update.read && <span className="update-count">New</span>}
                  </li>
                ))}
              </ul>
            ) : <p className="community-muted">New game stats and stat corrections appear here.</p>}
          </section>
        </>
      )}
    </>
  )
}

export function TrackPlayer({ playerId, community }) {
  const [pending, setPending] = useState(false)
  const [error, setError] = useState('')
  const tracked = community.tracking.players.some(player => player.player_key === playerTrackingKey(playerId))

  async function toggle() {
    if (!community.user) {
      community.setDialog('create')
      return
    }
    setPending(true)
    setError('')
    try {
      await community.changeTracking(playerId, !tracked)
    } catch (failure) {
      setError(failure.message)
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="track-player">
      <button className={`button ${tracked ? 'primary' : 'secondary'}`} type="button" aria-pressed={tracked}
        disabled={pending || (!!community.user && !community.trackingReady)} onClick={toggle}>
        {tracked ? <BellRing size={17} /> : <Bell size={17} />}
        {tracked ? 'Tracking' : 'Track player'}
      </button>
      {(error || community.trackingError) && <p role="alert">{error || community.trackingError}</p>}
    </div>
  )
}

export function Comments({ statId, community }) {
  const [open, setOpen] = useState(false)
  return (
    <>
      <button type="button" className="button text-button stat-comments-toggle" aria-expanded={open} onClick={() => setOpen(!open)}>
        <MessageCircle size={17} /> Comments
      </button>
      {open && <CommentThread statId={statId} community={community} />}
    </>
  )
}

function CommentThread({ statId, community }) {
  const path = `/stats/${encodeURIComponent(statId)}/comments/`
  const [comments, setComments] = useState([])
  const [cursor, setCursor] = useState(null)
  const [draft, setDraft] = useState('')
  const [loading, setLoading] = useState(true)
  const [posting, setPosting] = useState(false)
  const [loadError, setLoadError] = useState('')
  const [postError, setPostError] = useState('')

  const load = useCallback(async (before, signal) => {
    setLoading(true)
    setLoadError('')
    try {
      const data = await communityRequest(before ? `${path}?before=${before}` : path, { signal })
      if (signal?.aborted) return
      setComments(current => [...current, ...data.comments.filter(comment => !current.some(item => item.id === comment.id))])
      setCursor(data.next)
    } catch (error) {
      if (!signal?.aborted) setLoadError(error.message)
    } finally {
      if (!signal?.aborted) setLoading(false)
    }
  }, [path])

  useEffect(() => {
    const controller = new AbortController()
    load(null, controller.signal)
    return () => controller.abort()
  }, [load])

  async function submit(event) {
    event.preventDefault()
    setPosting(true)
    setPostError('')
    try {
      const data = await communityRequest(path, { body: { body: draft } })
      setComments(current => [data.comment, ...current.filter(comment => comment.id !== data.comment.id)])
      setDraft('')
    } catch (error) {
      setPostError(error.message)
    } finally {
      setPosting(false)
    }
  }

  return (
    <section className="comment-thread" aria-label="Stat comments">
      {community.user ? (
        <form className="community-form comment-form" onSubmit={submit}>
          <label>Comment<textarea value={draft} onChange={event => setDraft(event.target.value)}
            placeholder="What do you think?" maxLength={500} rows={2} required disabled={posting} /></label>
          {postError && <p className="community-error" role="alert">{postError}</p>}
          <button className="button primary" disabled={posting || !draft.trim()}>Post comment</button>
        </form>
      ) : <button className="button text-button" type="button" onClick={() => community.setDialog('sign-in')}>Sign in to comment</button>}
      {comments.length > 0 && (
        <ul className="comment-list">
          {comments.map(comment => (
            <li key={comment.id}>
              <div><strong>{comment.author}</strong> <time dateTime={comment.created_at}>{communityDate(comment.created_at)}</time></div>
              <p>{comment.body}</p>
            </li>
          ))}
        </ul>
      )}
      {loading && <p role="status">Loading comments…</p>}
      {!loading && !loadError && comments.length === 0 && <p>No comments yet.</p>}
      {loadError && <p className="community-error" role="alert">{loadError}</p>}
      {!loading && (cursor || loadError) && (
        <button type="button" className="button text-button" onClick={() => load(cursor)}>
          {loadError ? 'Retry comments' : 'Older comments'}
        </button>
      )}
    </section>
  )
}
