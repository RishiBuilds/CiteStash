import React, { useEffect, useRef, useState } from 'react'

const categories = {
  added: 'First saved version',
  updated: 'Changed or re-extracted',
  unchanged: 'Same content and extractor',
  skipped: 'Excluded or unsupported',
  failed: 'Read or extraction failed',
  deleted: 'Missing after a full scan',
}

function Report({ result }) {
  return <section className="report">
    {result.complete ? <h2 role="status">Scan complete</h2> :
      <div role="alert">
        <h2>Scan incomplete</h2>
        Successful imports were saved. No sources were marked deleted.
        Check the issues below and retry the import.
      </div>}
    <dl className="counts">
      {Object.entries(categories).map(([key, explanation]) =>
        <div key={key}>
          <dt>{key}</dt>
          <dd>{result.counts[key]}</dd>
          <dd>{explanation}</dd>
        </div>)}
    </dl>
    {result.notices.length > 0 && <h2>Scan details</h2>}
    {result.notices.map(({ status, source, reason }, i) =>
      <div className="issue" key={i}>
        <span className="badge" data-state={status}>{status}</span>
        <div><bdi>{source}</bdi><p>{reason}</p></div>
      </div>)}
    {result.omitted_notices > 0 && <p>{result.omitted_notices} more notices omitted. Counts include all files processed.</p>}
  </section>
}

export function ImportScreen({ active, roots, importRoot, onChange }) {
  const [id, setId] = useState(roots[0]?.id)
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const pending = useRef()
  useEffect(() => () => pending.current?.abort(), [])

  async function start() {
    if (pending.current || !id) return
    const controller = pending.current = new AbortController()
    setBusy(true)
    setError('')
    setResult(null)
    try {
      const report = await importRoot(id, controller.signal)
      if (!controller.signal.aborted) setResult(report)
    } catch (reason) {
      if (!controller.signal.aborted) setError(typeof reason === 'string'
        ? reason + '. Check the server and authorized folder before retrying.'
        : 'Could not confirm the scan result. Check History and the local server before retrying.')
    } finally {
      if (!controller.signal.aborted) {
        pending.current = null
        setBusy(false)
        onChange()
      }
    }
  }

  if (!active) return null
  return <main className="workspace library">
    <h1>Import a folder</h1>
    {!roots.length ? <p>No authorized folders. Restart CiteStash with <strong>--root</strong> followed by a folder path.</p> : <>
      <p>Scan an authorized folder for changes. Your original files stay untouched.</p>
      <div className="controls">
        <label>Authorized folder
          <select value={id} disabled={busy} onChange={event => {
            setId(event.target.value)
            setResult(null)
            setError('')
          }}>
            {roots.map((root, i) => <option key={root.id} value={root.id}>
              {root.name}{roots.some(r => r !== root && r.name === root.name) && ' (root ' + (i + 1) + ')'}
            </option>)}
          </select>
        </label>
        <button className="primary" disabled={busy} onClick={start}>{busy ? 'Importing…' : 'Import folder'}</button>
      </div>
      {busy && <p role="status">Scanning files… You can switch screens while this runs.</p>}
      {error && <p role="alert">{error}</p>}
      {result && <Report result={result} />}
    </>}
  </main>
}

const pageSize = 20

function Page({ read, path, empty, children }) {
  const [offset, setOffset] = useState(0)
  const [rows, setRows] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    const controller = new AbortController()
    const separator = path.includes('?') ? '&' : '?'
    const params = new URLSearchParams({ offset, limit: pageSize + 1 })
    read(path + separator + params, controller.signal)
      .then(items => { if (!controller.signal.aborted) setRows(items) })
      .catch(status => {
        if (!controller.signal.aborted) setError(status === 409
          ? 'Vault unavailable. Check the vault or use Import to add files.'
          : 'Could not load history. Check the local server.')
      })
    return () => controller.abort()
  }, [read, path, offset])

  function move(delta) {
    setRows(null)
    setOffset(offset + delta)
  }

  if (error) return <p role="alert">{error}</p>
  if (!rows) return <p role="status">Loading…</p>
  return <>
    {!rows.length && <p>{empty}</p>}
    {rows.slice(0, pageSize).map(children)}
    {(offset > 0 || rows.length > pageSize) && <div className="pager">
      <button className="secondary" disabled={!offset} onClick={() => move(-pageSize)}>Previous</button>
      Page {offset / pageSize + 1}
      <button className="secondary" disabled={rows.length <= pageSize} onClick={() => move(pageSize)}>Next</button>
    </div>}
  </>
}

function Version({ item, read, onPassage }) {
  const [expanded, setExpanded] = useState(false)
  return <article className="version">
    <div className="row">
      <div>
        <strong>Version {item.version}</strong>{item.is_current && <span className="badge">Latest saved</span>}
        <p>{item.imported_at} UTC · {item.reason}</p>
      </div>
      {item.citation_id ?
        <button className="secondary" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Hide passages' : 'View passages'}
        </button> : <p>No saved passages</p>}
    </div>
    {expanded && <Page read={read} path={'versions/' + item.version_id + '/passages'} empty="No saved passages">
      {hit => <button className="hit" key={hit.citation_id} onClick={() => onPassage(hit)}>
        <span className="citation">{hit.citation}</span>
        <span className="excerpt" dir="auto">{hit.excerpt}</span>
        <span className="open">Full passage →</span>
      </button>}
    </Page>}
  </article>
}

function State({ source }) {
  return <span className="badge" data-state={source.state}>{source.state}</span>
}

export function History({ read, onPassage }) {
  const [filter, setFilter] = useState('')
  const [selected, select] = useState(null)
  const path = 'sources' + (filter ? '?state=' + filter : '')
  return <main className="workspace library">
    <h1>Version history</h1>
    <p>Saved extracts only. CiteStash does not store a copy of the original file.</p>
    <section hidden={!!selected}>
      <div className="controls">
        <label>Source status
          <select value={filter} onChange={event => setFilter(event.target.value)}>
            <option value="">All sources</option>
            <option value="present">Present</option>
            <option value="failed">Failed</option>
            <option value="deleted">Deleted</option>
            <option value="pending">Pending</option>
          </select>
        </label>
      </div>
      <Page key={path} read={read} path={path} empty="No matching sources">
        {(source, i) => <div className="row source" key={source.version_id || i}>
          <State source={source} />
          <bdi>{source.root}/{source.source}</bdi>
          {source.version_id ?
            <button className="secondary" onClick={() => select(source)}>Versions →</button>
            : <p>No saved version</p>}
        </div>}
      </Page>
    </section>
    {selected && <section>
      <div className="controls">
        <button className="secondary" onClick={() => select(null)}>← All sources</button>
      </div>
      <div className="row"><State source={selected} /><h2><bdi>{selected.root}/{selected.source}</bdi></h2></div>
      <Page read={read} path={'history/' + selected.version_id} empty="No saved versions">
        {item => <Version key={item.version_id} item={item} read={read} onPassage={onPassage} />}
      </Page>
    </section>}
  </main>
}
