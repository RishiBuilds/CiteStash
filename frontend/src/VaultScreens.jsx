import React, { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { SourceLabel } from './Art'
import { CitationChip } from './CitationChip'
import { Icon } from './Icon'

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
    {result.complete ? <h2 role="status"><Icon name="check" />Scan complete</h2> :
      <div role="alert">
        <h2><Icon name="failed" />Scan incomplete</h2>
        Successful imports were saved. No sources were marked deleted.
        Check the issues below and retry the import.
      </div>}
    <dl className="counts">
      {Object.entries(categories).map(([key, explanation]) =>
        <div className="pane" key={key} data-state={key}>
          <dt><Icon name={key} />{key}</dt>
          <dd>{result.counts[key]}</dd>
          <dd>{explanation}</dd>
        </div>)}
    </dl>
    {result.notices.length > 0 && <h2>Scan details</h2>}
    {result.notices.map(({ status, source, reason }, i) =>
      <div className="issue pane" key={i}>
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
  return <main className="workspace">
    <h1>Import a <span>folder</span></h1>
    {!roots.length ? <div className="blank pane">
      <Icon name="folder" /><h2>No authorized folders</h2>
      <p>Restart CiteStash with <strong>--root</strong> followed by a folder path.</p>
    </div> : <>
      <p>Scan an authorized folder for changes. Your original files stay untouched.</p>
      <div className="controls pane">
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
        <button className="primary" disabled={busy} onClick={start}>
          <Icon name={busy ? 'updated' : 'Import'} />{busy ? 'Importing…' : 'Import folder'}
        </button>
      </div>
      {busy && <div role="status" className="blank pane scanning">
        <Icon name="updated" /><h2>Scanning files…</h2>
        <p>You can switch screens while this runs.</p>
      </div>}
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
  if (!rows) return <p className="loading" role="status">Loading…</p>
  return <>
    {!rows.length && <div className="blank pane"><Icon name="History" /><h2>{empty}</h2></div>}
    {rows.slice(0, pageSize).map(children)}
    {(offset > 0 || rows.length > pageSize) && <div className="pager">
      <button className="secondary" disabled={!offset} onClick={() => move(-pageSize)}>Previous</button>
      Page {offset / pageSize + 1}
      <button className="secondary" disabled={rows.length <= pageSize} onClick={() => move(pageSize)}>Next</button>
    </div>}
  </>
}

const reasons = new Map([
  ['initial', 'First import'],
  ['changed', 'Content changed'],
  ['re-extraction', 'Re-extracted'],
])

function Version({ item, read, onPassage }) {
  const [expanded, setExpanded] = useState(false)
  return <article className="version pane" data-current={!!item.is_current}>
    <div className="row">
      <div>
        <strong>Version {item.version}</strong>{item.is_current && <span className="badge">Latest saved</span>}
        <p>{item.imported_at} UTC · {reasons.get(item.reason) ?? item.reason}</p>
      </div>
      {item.citation_id ?
        <button className="secondary" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          {expanded ? 'Hide passages' : 'View passages'}<Icon name={expanded ? 'up' : 'down'} />
        </button> : <p>No saved passages</p>}
    </div>
    {expanded && <Page read={read} path={'versions/' + item.version_id + '/passages'} empty="No saved passages">
      {hit => <div className="saved" key={hit.citation_id}>
        <CitationChip hit={hit} />
        <button className="hit" onClick={() => onPassage(hit)} aria-label={'Full passage ' + hit.citation}>
          <span className="excerpt" dir="auto">{hit.excerpt}</span>
          <span className="open">Full passage <Icon name="arrow" /></span>
        </button>
      </div>}
    </Page>}
  </article>
}

function State({ source }) {
  return <span className="badge" data-state={source.state}>{source.state}</span>
}

export function History({ read, onPassage }) {
  const [filter, setFilter] = useState('')
  const [selected, select] = useState(null)
  const opener = useRef()
  const back = useRef()
  useLayoutEffect(() => {
    if (selected) back.current.focus()
    else opener.current?.focus()
  }, [selected])
  const path = 'sources' + (filter ? '?state=' + filter : '')
  return <main className="workspace">
    <h1>Version <span>history</span></h1>
    <p>Saved extracts only. CiteStash does not store a copy of the original file.</p>
    <section hidden={!!selected}>
      <div className="filter">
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
        {(source, i) => <div className="source pane" key={source.version_id || i}>
          <div className="source-label"><SourceLabel item={source} /></div>
          <State source={source} />
          {source.version_id ?
            <button className="secondary" onClick={event => {
              opener.current = event.currentTarget
              select(source)
            }}>Versions <Icon name="arrow" /></button>
            : <p>No saved version</p>}
        </div>}
      </Page>
    </section>
    {selected && <section>
      <div className="selection">
        <button ref={back} className="secondary" onClick={() => select(null)}>← All sources</button>
        <h2 className="source-label"><SourceLabel item={selected} /></h2>
        <State source={selected} />
      </div>
      <div className="timeline">
        <Page read={read} path={'history/' + selected.version_id} empty="No saved versions">
          {item => <Version key={item.version_id} item={item} read={read} onPassage={onPassage} />}
        </Page>
      </div>
    </section>}
  </main>
}
