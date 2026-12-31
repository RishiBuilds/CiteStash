import React, { useEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import { VaultArt } from './Art'
import { ImportScreen, History } from './VaultScreens'
import './style.css'

const paths = {
  lock: 'M7 10V7a5 5 0 0 1 10 0v3 M5 10h14v11H5z M12 14v3',
  eye: 'M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  hide: 'M3 3l18 18M9 5q7-2 13 7l-3 4M5 8l-3 4q6 9 13 7M10 10a3 3 0 0 0 4 4',
  key: 'M13 11a6 6 0 1 0-1-5 6 6 0 0 0 1 5L3 20v2h4v-3h3v-3h3l2-3',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  shield: 'M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6',
  close: 'M5 5l14 14M19 5 5 19',
  file: 'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h5',
  copy: 'M8 8h12v13H8zM4 16V3h12',
  check: 'M4 12l5 5L20 6',
}

function Icon({ name }) {
  return <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24"
    stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round"
    strokeLinejoin="round"><path d={paths[name]} /></svg>
}

async function request(path, token, signal, csrf) {
  const headers = { Authorization: 'Bearer ' + token }
  if (csrf) headers['X-CSRF-Token'] = csrf
  const response = await fetch('/api/' + path, {
    method: csrf ? 'POST' : 'GET', headers,
    cache: 'no-store', redirect: 'error', credentials: 'omit', signal,
  })
  if (csrf && response.status === 409) throw (await response.json()).detail
  if (!response.ok) throw response.status
  return response.json()
}

function Unlock({ onOpen, expired }) {
  const input = useRef()
  const pending = useRef()
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  useEffect(() => () => pending.current?.abort(), [])

  async function connect(event) {
    event.preventDefault()
    const token = input.current.value.trim()
    if (!token || busy) return
    input.current.value = ''
    setVisible(false)
    setBusy(true)
    setError('')
    const controller = pending.current = new AbortController()
    try {
      const info = await request('session', token, controller.signal)
      if (!controller.signal.aborted) onOpen(token, info)
    } catch (status) {
      if (controller.signal.aborted) return
      setBusy(false)
      setError(status === 401 ? 'Invalid session token. Check the terminal and try again.'
        : 'Could not connect. Check that CiteStash is running.')
      input.current.focus()
    }
  }

  return <main className="welcome">
    <section className="unlock">
      <div className="drawing"><VaultArt /></div>
      <form onSubmit={connect} autoComplete="off">
        <h1>Open your vault</h1>
        <p>Enter the session token printed in the terminal where you started CiteStash.</p>
        <label htmlFor="token">Session token</label>
        <div className="field">
          <Icon name="key" />
          <input ref={input} id="token" type={visible ? 'text' : 'password'}
            autoComplete="off" autoCapitalize="none" spellCheck={false}
            required readOnly={busy} maxLength={128} placeholder="Paste your session token" />
          <button type="button" className="icon" aria-label={visible ? 'Hide token' : 'Show token'}
            onClick={() => setVisible(!visible)}><Icon name={visible ? 'hide' : 'eye'} /></button>
        </div>
        {(error || expired) && <p role="alert">{error || 'Session expired. Enter the current token.'}</p>}
        <button className="primary" disabled={busy}>{busy ? 'Connecting…' : 'Unlock vault'}<Icon name="arrow" /></button>
        <small><Icon name="shield" />Token stays in memory until you lock or refresh.</small>
      </form>
    </section>
  </main>
}

function Passage({ hit, read, close }) {
  const dialog = useRef()
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)
  const [copy, setCopy] = useState('Copy citation')

  useEffect(() => {
    const el = dialog.current
    el.showModal()
    const controller = new AbortController()
    read('passages/' + encodeURIComponent(hit.citation_id), controller.signal)
      .then(setData).catch(() => setFailed(true))
    return () => { controller.abort(); el.close() }
  }, [hit, read])

  async function copyCitation() {
    try {
      await navigator.clipboard.writeText(data.citation + '\n' + data.citation_id)
      setCopy('Copied')
    } catch {
      setCopy('Select the citation below to copy')
    }
  }

  return <dialog ref={dialog} onCancel={close} aria-labelledby="passage-title">
    <div className="dialog-title">
      <h2 id="passage-title">Full passage</h2>
      <button className="icon" aria-label="Close passage" onClick={close}><Icon name="close" /></button>
    </div>
    <div className="reader">
      <p className="citation">{data?.citation || hit.citation}</p>
      {failed ? <p role="alert">This passage could not be opened.</p> : !data ?
        <p role="status">Loading passage…</p> : <>
        {(!data.is_current || data.state !== 'present') &&
          <p className="notice">Saved version{!data.is_current && ' · superseded'} · Source {data.state}</p>}
        <div className="body" dir="auto">{data.body}</div>
        <button className="secondary" onClick={copyCitation}>
          <Icon name={copy === 'Copied' ? 'check' : 'copy'} />{copy}
        </button>
        <code>{data.citation_id}</code>
        <small>Saved extract only. CiteStash does not store a copy of the original file.</small>
      </>}
    </div>
  </dialog>
}

function Search({ read, onPassage }) {
  const pending = useRef()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => () => pending.current?.abort(), [])

  async function find(event) {
    event.preventDefault()
    const value = query.trim()
    if (!value) return
    const controller = pending.current = new AbortController()
    setResults(null)
    setMessage('')
    setBusy(true)
    try {
      const rows = await read('search?' + new URLSearchParams({ q: value, limit: 50 }), controller.signal)
      if (!controller.signal.aborted) setResults(rows)
    } catch (status) {
      if (controller.signal.aborted) return
      if (status === 'secret') setMessage('Remove the session token from your search.')
      else if (status === 409) setMessage('Vault unavailable. Check the vault directory or use Import to add files.')
      else setMessage('Search failed. Check the local server and try again.')
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }

  return <main className="workspace">
    <h1>Search your vault</h1>
    <form role="search" onSubmit={find}>
      <div className="field">
        <Icon name="search" />
        <input aria-label="Search your vault" autoFocus autoComplete="off" spellCheck={false}
          placeholder="Search documents, notes and more…" value={query} maxLength={2048}
          onChange={event => {
            pending.current?.abort()
            setBusy(false)
            setResults(null)
            setMessage('')
            setQuery(event.target.value)
          }} />
      </div>
      <button disabled={!query.trim() || busy} className="primary">Search</button>
    </form>
    {message && <p role="alert">{message}</p>}
    <div role="status">
      {busy && 'Searching…'}
      {results?.length > 0 && (results.length === 50 ? 'Top 50 passages' :
        results.length + (results.length === 1 ? ' passage' : ' passages'))}
    </div>
    {!busy && !message && !results?.length && <section className="empty">
      {results ? <Icon name="search" /> : <VaultArt />}
      <h2>{results ? 'No matching passages' : 'Find a passage'}</h2>
      <p>{results ? 'Try fewer words or a different spelling.' :
        'Search by keyword to see saved text and its source citation.'}</p>
    </section>}
    {results?.map(hit => <button key={hit.citation_id} className="hit" onClick={() => onPassage(hit)}>
      <span className="citation"><Icon name="file" />{hit.citation}</span>
      <span className="excerpt" dir="auto">{hit.excerpt}</span>
      <span className="open">Full passage <Icon name="arrow" /></span>
    </button>)}
  </main>
}

function App() {
  const [session, setSession] = useState(null)
  const [screen, setScreen] = useState('Search')
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState(null)
  const [expired, setExpired] = useState(false)
  const [generation, setGeneration] = useState(0)
  function lock(timeout = false) {
    setSession(null)
    setSelected(null)
    setScreen('Search')
    setExpired(timeout)
    setGeneration(n => n + 1)
  }
  useEffect(() => {
    function forget() { flushSync(() => lock()) }
    window.addEventListener('pagehide', forget)
    return () => window.removeEventListener('pagehide', forget)
  }, [])

  function open(token, { roots, csrf_token: csrf }) {
    async function call(path, signal, write = false) {
      try {
        const decoded = decodeURIComponent(path)
        if (decoded.includes(token) || decoded.includes(csrf)) throw 'secret'
        return await request(path, token, signal, write ? csrf : undefined)
      } catch (status) {
        if (status === 401 && !signal.aborted) lock(true)
        throw status
      }
    }
    function importRoot(id, signal) {
      if (!csrf || !roots.some(root => root.id === id)) throw 403
      return call('import/' + encodeURIComponent(id), signal, true)
    }
    setSession({ roots, read: call, importRoot })
  }

  return <>
    <header>
      <div className="brand"><img src="/assets/mark.svg" alt="" width="36" height="36" />CiteStash</div>
      {session && <nav aria-label="Vault">
        {['Search', 'Import', 'History'].map(name =>
          <button key={name} aria-label={name === 'Search' ? 'Vault search' : name}
            aria-current={screen === name ? 'page' : undefined}
            onClick={() => setScreen(name)}>{name}</button>)}
      </nav>}
      <div className="status"><span className="dot" /> Local only</div>
      {session && <button className="secondary" onClick={() => lock()}><Icon name="lock" />Lock vault</button>}
    </header>
    {session ? <>
      {screen === 'Search' && <Search read={session.read} onPassage={setSelected} />}
      <ImportScreen active={screen === 'Import'} roots={session.roots} importRoot={session.importRoot}
        onChange={() => setRevision(n => n + 1)} />
      {screen === 'History' && <History key={revision} read={session.read} onPassage={setSelected} />}
      {selected && <Passage hit={selected} read={session.read} close={() => setSelected(null)} />}
    </> : <Unlock key={generation} onOpen={open} expired={expired} />}
  </>
}

createRoot(document.getElementById('root')).render(<App />)
