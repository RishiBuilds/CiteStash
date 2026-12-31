import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { flushSync } from 'react-dom'
import { VaultMark } from './Art'
import { VaultIllustration } from './VaultIllustration'
import { CitationChip } from './CitationChip'
import { ImportScreen, History } from './VaultScreens'
import { Icon } from './Icon'
import { Search } from './Search'
import { Palette, PaletteButton } from './Palette'
import './style.css'
import './glass.css'
import './palette.css'
import './motion.css'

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
    <form className="unlock pane" onSubmit={connect} autoComplete="off">
      <VaultIllustration />
      <h1>Open your <span>vault</span></h1>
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
  </main>
}

function Passage({ hit, read, close }) {
  const dialog = useRef()
  const [data, setData] = useState(null)
  const [failed, setFailed] = useState(false)

  useLayoutEffect(() => {
    const el = dialog.current
    el.showModal()
    const controller = new AbortController()
    read('passages/' + encodeURIComponent(hit.citation_id), controller.signal)
      .then(setData).catch(() => setFailed(true))
    return () => { controller.abort(); el.close() }
  }, [hit, read])

  return <dialog className="pane passage" ref={dialog} onCancel={close} aria-labelledby="passage-title">
    <div className="dialog-title">
      <h2 id="passage-title"><Icon name="file" />Full passage</h2>
      <button className="icon" aria-label="Close passage" onClick={close}><Icon name="close" /></button>
    </div>
    <div className="reader" tabIndex={0} role="region" aria-label="Saved extract">
      <p className="citation"><bdi>{data?.citation || hit.citation}</bdi></p>
      {failed ? <p role="alert">This passage could not be opened.</p> : !data ?
        <p role="status">Loading passage…</p> : <>
        {(!data.is_current || data.state !== 'present') &&
          <p className="notice">Saved version{!data.is_current && ' · superseded'} · Source {data.state}</p>}
        <CitationChip hit={data} reader />
        <div className="body" dir="auto">{data.body}</div>
        <h3>Citation ID</h3>
        <code>{data.citation_id}</code>
        <small><Icon name="shield" />Saved extract only. CiteStash does not store a copy of the original file.</small>
      </>}
    </div>
  </dialog>
}

function App() {
  const [session, setSession] = useState(null)
  const [screen, setScreen] = useState('Search')
  const [theme, setTheme] = useState('dark')
  const nextTheme = theme === 'dark' ? 'light' : 'dark'
  const [revision, setRevision] = useState(0)
  const [selected, setSelected] = useState(null)
  const [expired, setExpired] = useState(false)
  const [generation, setGeneration] = useState(0)
  const [palette, setPalette] = useState(false)
  const search = useRef()
  const activeTab = useRef()

  useEffect(() => {
    if (!session) return
    function shortcut(event) {
      if (event.isComposing || event.altKey || event.shiftKey || event.ctrlKey === event.metaKey ||
          event.key.toLowerCase() !== 'k') return
      event.preventDefault()
      if (!event.repeat) setPalette(true)
    }
    window.addEventListener('keydown', shortcut)
    return () => window.removeEventListener('keydown', shortcut)
  }, [session])

  function navigate(destination, term) {
    flushSync(() => {
      setPalette(false)
      setSelected(null)
      setScreen(destination)
    })
    if (destination === 'Search') search.current.activate(term)
    else activeTab.current.focus()
  }

  function lock(timeout = false) {
    setPalette(false)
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

  return <div className="glass" data-theme={theme}>
    <header>
      <div className="brand"><VaultMark />CiteStash</div>
      {session && <nav aria-label="Vault">
        {['Search', 'Import', 'History'].map(name =>
          <button key={name} aria-label={name === 'Search' ? 'Vault search' : name}
            ref={screen === name ? activeTab : null}
            aria-current={screen === name ? 'page' : undefined}
            onClick={() => setScreen(name)}>
            <Icon name={name === 'Search' ? 'search' : name} />{name}
          </button>)}
      </nav>}
      <div className="status"><span className="dot" /> Local only</div>
      {session && <PaletteButton open={() => setPalette(true)} />}
      <button className="theme" aria-label={'Switch to ' + nextTheme + ' theme'}
        onClick={() => setTheme(nextTheme)}><Icon name={theme === 'dark' ? 'sun' : 'moon'} /></button>
      {session && <button className="secondary" aria-label="Lock vault" onClick={() => lock()}>
        <Icon name="lock" /><span>Lock vault</span>
      </button>}
    </header>
    {session ? <>
      {screen === 'Search' && <Search ref={search} read={session.read} onPassage={setSelected} />}
      <ImportScreen active={screen === 'Import'} roots={session.roots} importRoot={session.importRoot}
        onChange={() => setRevision(n => n + 1)} />
      {screen === 'History' && <History key={revision} read={session.read} onPassage={setSelected} />}
      {selected && <Passage hit={selected} read={session.read} close={() => setSelected(null)} />}
      {palette && <Palette close={() => setPalette(false)} navigate={navigate}
        nextTheme={nextTheme} toggleTheme={() => setTheme(nextTheme)} />}
    </> : <Unlock key={generation} onOpen={open} expired={expired} />}
  </div>
}

createRoot(document.getElementById('root')).render(<App />)
