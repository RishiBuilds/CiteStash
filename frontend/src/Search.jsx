import React, { useEffect, useImperativeHandle, useRef, useState } from 'react'
import { Icon } from './Icon'
import { VaultIllustration } from './VaultIllustration'
import { SourceLabel } from './Art'
import { CitationChip } from './CitationChip'

function Excerpt({ text, query }) {
  const words = new Set(query.toLowerCase().match(/[\p{L}\p{N}]+/gu))
  return <p dir="auto">{text.split(/([\p{L}\p{N}]+)/u).map((part, i) =>
    words.has(part.toLowerCase()) ? <mark key={i}>{part}</mark> : part)}</p>
}

function Result({ hit, onPassage, query }) {
  return <article className="result">
    <button className="source-link" onClick={() => onPassage(hit)} aria-label={hit.citation}>
      <SourceLabel item={hit} link />
      <span className="sr-only">{hit.citation}</span>
    </button>
    <CitationChip hit={hit} />
    <Excerpt text={hit.excerpt} query={query} />
  </article>
}

export function Search({ ref, read, onPassage }) {
  const field = useRef()
  const pending = useRef()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [message, setMessage] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => () => pending.current?.abort(), [])

  useImperativeHandle(ref, () => ({
    activate(term) {
      field.current.focus()
      if (term) {
        setQuery(term)
        find(term)
      } else field.current.select()
    },
  }))

  function submit(event) {
    event.preventDefault()
    if (!busy && query.trim()) find(query.trim())
  }

  async function find(value) {
    pending.current?.abort()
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

  function update(value) {
    pending.current?.abort()
    setBusy(false)
    setResults(null)
    setMessage('')
    setQuery(value)
  }

  return <main className="finder">
    <h1>Search your <span>vault</span></h1>
    <form role="search" onSubmit={submit}>
      <Icon name="search" />
      <input aria-label="Search your vault" ref={field} autoFocus autoComplete="off" spellCheck={false}
        placeholder="Search saved passages…" value={query} maxLength={2048}
        onChange={event => update(event.target.value)} />
      {query && <button type="button" className="clear" aria-label="Clear search"
        onClick={() => { update(''); field.current.focus() }}><Icon name="close" /></button>}
      <button type="submit" disabled={!query.trim() || busy}>Search<Icon name="enter" /></button>
    </form>
    {message && <p role="alert">{message}</p>}
    <div className="summary" role="status">
      {busy && 'Searching…'}
      {results?.length > 0 && (results.length === 50 ? 'Top 50 passages' :
        results.length + (results.length === 1 ? ' passage' : ' passages'))}
    </div>
    {!busy && !message && !results?.length && <section className="start">
      {results ? <Icon name="search" /> : <VaultIllustration />}
      <h2>{results ? 'No matching passages' : 'Find a passage'}</h2>
      <p>{results ? 'Try fewer words or a different spelling.' :
        'Search by keyword to see saved text and its source citation.'}</p>
    </section>}
    {results?.map(hit => <Result key={hit.citation_id} hit={hit} query={query} onPassage={onPassage} />)}
  </main>
}
