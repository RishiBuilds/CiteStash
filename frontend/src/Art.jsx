import React from 'react'
import { Icon } from './Icon'

export function VaultMark() {
  return <svg aria-hidden="true" width="40" height="40" viewBox="0 0 40 40">
    <defs>
      <linearGradient id="prism" x1="0" y1="0" x2="1" y2=".8">
        <stop stopColor="#b3faff" /><stop offset=".5" stopColor="#19cf9f" />
        <stop offset="1" stopColor="#289ed6" />
      </linearGradient>
    </defs>
    <g fill="url(#prism)" stroke="url(#prism)" strokeWidth="1.5" strokeLinejoin="round">
      <path d="m2 27 18-9 18 9-18 10Z" fillOpacity=".45" />
      <path d="m2 20 18-9 18 9-18 10Z" fillOpacity=".78" />
      <path d="m2 13 18-10 18 10-18 10Z" />
    </g>
    <path fill="white" d="m13 13 7-4 7 4-7 4Z" />
  </svg>
}

function FileIcon({ name }) {
  const extension = name.split('.').pop().toUpperCase()
  const type = /^[A-Z0-9]{1,4}$/.test(extension) ? extension : 'FILE'
  return <span className="file-icon" data-type={type} aria-hidden="true">
    <svg width="42" height="46" viewBox="0 0 42 46" fill="currentColor" stroke="currentColor"
      strokeWidth="1.6" strokeLinejoin="round">
      <path d="M9 7q0-4 4-4h15l10 10v26q0 4-4 4H13q-4 0-4-4Z" fillOpacity=".13" />
      <path d="M27 3v8q0 3 3 3h8" fillOpacity=".35" />
    </svg>
    <span>{type}</span>
  </span>
}

export function SourceLabel({ item, link = false }) {
  const path = item.root + '/' + item.source
  const split = path.lastIndexOf('/')
  const name = path.slice(split + 1)
  return <>
    <FileIcon name={name} />
    <span>
      <bdi>{name}</bdi>{link && <Icon name="open" />}
      <span className="directory"><Icon name="folder" /><bdi>{path.slice(0, split)}</bdi></span>
    </span>
  </>
}
