import React from 'react'

const paths = {
  keyboard: 'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM6 9h.2M10 9h.2M14 9h.2M18 9h.2M6 12h.2M10 12h.2M14 12h.2M18 12h.2M8 15h8',
  lock: 'M7 10V7a5 5 0 0 1 10 0v3 M5 10h14v11H5z M12 14v3',
  eye: 'M2 12Q12-3 22 12 12 27 2 12ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
  hide: 'M3 3l18 18M9 5q7-2 13 7l-3 4M5 8l-3 4q6 9 13 7M10 10a3 3 0 0 0 4 4',
  key: 'M13 11a6 6 0 1 0-1-5 6 6 0 0 0 1 5L3 20v2h4v-3h3v-3h3l2-3',
  arrow: 'M4 12h16m-7-7 7 7-7 7',
  open: 'M5 19 18 6M6 6h12v12',
  shield: 'M12 2 3 6v5q0 7 9 11 9-4 9-11V6ZM8 12l3 3 5-6',
  search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0ZM15 15l6 6',
  close: 'M5 5l14 14M19 5 5 19',
  file: 'M5 2h9l5 5v15H5ZM14 2v6h5M9 12h6m-6 4h5',
  copy: 'M10 8h9q2 0 2 2v9q0 2-2 2h-9q-2 0-2-2v-9q0-2 2-2ZM4 16q-1 0-1-2V5q0-2 2-2h9q2 0 2 1',
  Import: 'M12 16V3M6 9l6-6 6 6M3 14v4q0 3 3 3h12q3 0 3-3v-4',
  History: 'M3 10a9 9 0 1 1 1 7M3 4v6h6m3-3v5l3 2',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0ZM12 1v2m0 18v2M1 12h2m18 0h2M4 4l1.5 1.5m13 13L20 20M20 4l-1.5 1.5m-13 13L4 20',
  moon: 'M21 14A9.5 9.5 0 0 1 10 3a9.5 9.5 0 1 0 11 11Z',
  folder: 'M2 7V6q0-2 2-2h5l3 3h8q2 0 2 2v9q0 2-2 2H4q-2 0-2-2ZM2 10h20',
  enter: 'M20 5v7q0 3-3 3H4m5 5-5-5 5-5',
  quote: 'M3 6h7v7l-4 5H3l3-5H3zM14 6h7v7l-4 5h-3l3-5h-3z',
  check: 'M4 12l5 5L20 6',
  added: 'M4 12h16M12 4v16',
  updated: 'M3 10a9 9 0 0 1 16-4l2 3M21 3v6h-6M21 14a9 9 0 0 1-16 4l-2-3M3 21v-6h6',
  unchanged: 'M5 9h14M5 15h14',
  skipped: 'M4 6v12l10-6ZM19 5v14',
  failed: 'M12 3 2 21h20ZM12 10v4m0 3v.1',
  deleted: 'M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7',
  down: 'm6 9 6 6 6-6',
  up: 'm6 15 6-6 6 6',
}

export function Icon({ name }) {
  return <svg aria-hidden="true" width="20" height="20" viewBox="0 0 24 24"
    stroke="currentColor" strokeWidth="1.8" fill="none" strokeLinecap="round"
    strokeLinejoin="round"><path d={paths[name]} /></svg>
}
