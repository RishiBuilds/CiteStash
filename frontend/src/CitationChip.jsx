import React, { useEffect, useState } from 'react'
import { Icon } from './Icon'

export function CitationChip({ hit, reader = false }) {
  const [copy, setCopy] = useState('')
  const path = hit.root + '/' + hit.source
  const name = path.slice(path.lastIndexOf('/') + 1)
  const location = hit.citation.slice((path + ' · ').length)

  useEffect(() => {
    if (copy !== 'Copied') return
    const timer = setTimeout(() => setCopy(''), 2000)
    return () => clearTimeout(timer)
  }, [copy])

  async function copyCitation() {
    try {
      await navigator.clipboard.writeText(hit.citation + '\n' + hit.citation_id)
      setCopy('Copied')
    } catch {
      setCopy(reader ? 'Select the citation and ID to copy them manually.' :
        'Copy unavailable. Open the passage to select the citation.')
    }
  }

  return <>
    <button className="cite-chip" onClick={copyCitation} title="Copy citation and ID"
      aria-label={reader ? 'Copy citation' : 'Copy citation for ' + name + ', ' + location}>
      <Icon name="quote" /><bdi>{reader ? (copy === 'Copied' ? 'Copied' : 'Copy citation') : location}</bdi>
      <Icon name={copy === 'Copied' ? 'check' : 'copy'} />
    </button>
    <span className={copy === 'Copied' ? 'sr-only' : 'copy-message'} role="status">{copy}</span>
  </>
}
