import React, { useLayoutEffect, useRef, useState } from 'react'
import { Icon } from './Icon'

const shortcut = navigator.platform.startsWith('Mac') ? '⌘ K' : 'Ctrl K'

export function PaletteButton({ open }) {
  return <button className="commands" aria-label="Open command palette" aria-haspopup="dialog"
    aria-keyshortcuts="Control+k Meta+k" title={'Command palette (' + shortcut + ')'} onClick={open}>
    <Icon name="keyboard" /><kbd>{shortcut}</kbd>
  </button>
}

export function Palette({ close, navigate, nextTheme, toggleTheme }) {
  const dialog = useRef()
  const input = useRef()
  const dismiss = useRef()
  const current = useRef()
  const [query, setQuery] = useState('')
  const [index, setIndex] = useState(0)
  const term = query.trim()
  const search = { label: 'Search your vault', icon: 'search', run: () => navigate('Search') }
  const commands = [
    search,
    { label: 'Import a folder', icon: 'Import', run: () => navigate('Import') },
    { label: 'Version history', icon: 'History', run: () => navigate('History') },
    { label: 'Switch to ' + nextTheme + ' theme', icon: nextTheme === 'light' ? 'sun' : 'moon',
      run: () => { close(); toggleTheme() } },
  ].filter(command => command.label.toLowerCase().includes(term.toLowerCase()))
  if (term) commands.push({
    label: <>Search for “<bdi>{term}</bdi>”</>, icon: 'search', run: () => navigate('Search', term),
  })

  useLayoutEffect(() => {
    const el = dialog.current
    el.showModal()
    input.current.focus()
    return () => el.close()
  }, [])

  useLayoutEffect(() => {
    current.current.scrollIntoView({ block: 'nearest' })
  }, [index, query])

  function keyDown(event) {
    if (event.nativeEvent.isComposing) return
    if (event.key === 'Tab') {
      event.preventDefault()
      const next = event.target === input.current ? dismiss : input
      next.current.focus()
    } else if (event.target === input.current) {
      if (event.key === 'ArrowUp' || event.key === 'ArrowDown') {
        event.preventDefault()
        const step = event.key === 'ArrowDown' ? 1 : -1
        setIndex((index + step + commands.length) % commands.length)
      } else if (event.key === 'Enter') {
        event.preventDefault()
        if (!event.repeat) commands[index].run()
      }
    }
  }

  return <dialog ref={dialog} className="pane palette" aria-label="Command palette"
    onCancel={close} onKeyDown={keyDown}>
    <div className="command-field">
      <Icon name="search" />
      <input ref={input} role="combobox" aria-expanded="true" aria-controls="commands"
        aria-activedescendant={'command-' + index} aria-autocomplete="list"
        aria-label="Search or choose a command" placeholder="Search or choose a command…"
        autoComplete="off" spellCheck={false} maxLength={2048} value={query}
        onChange={event => { setQuery(event.target.value); setIndex(0) }} />
      <button ref={dismiss} className="icon" onClick={close} aria-label="Close command palette">
        <Icon name="close" />
      </button>
    </div>
    <div id="commands" role="listbox" aria-label="Commands">
      {commands.map((command, i) => <div role="option" id={'command-' + i} key={i}
        aria-selected={index === i} ref={index === i ? current : null}
        onMouseDown={event => event.preventDefault()} onClick={command.run}>
        <Icon name={command.icon} /><span>{command.label}</span>
        {index === i && <Icon name="enter" />}
      </div>)}
    </div>
    <div className="command-hints" aria-hidden="true">
      <span><kbd>↑</kbd> <kbd>↓</kbd> Move</span>
      <span><kbd>Enter</kbd> Select</span>
      <span><kbd>Esc</kbd> Close</span>
    </div>
  </dialog>
}
