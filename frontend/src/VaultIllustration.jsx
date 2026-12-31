import React from 'react'

export function VaultIllustration() {
  return <svg aria-hidden="true" width="288" viewBox="0 0 300 210" fill="none">
    <defs>
      <linearGradient id="facet" x2="1" y2="1">
        <stop stopColor="#d6fff2" /><stop offset=".34" stopColor="#30dbae" />
        <stop offset=".68" stopColor="#078378" /><stop offset="1" stopColor="#8ae4ff" />
      </linearGradient>
      <linearGradient id="depth" x1="0" x2=".8" y2=".9">
        <stop stopColor="#0a2528" /><stop offset=".6" stopColor="#115552" />
        <stop offset="1" stopColor="#2a86a5" />
      </linearGradient>
      <radialGradient id="halo">
        <stop stopColor="#19cbaa" stopOpacity=".55" /><stop offset="1" stopColor="#37c9cf" stopOpacity="0" />
      </radialGradient>
    </defs>
    <ellipse cx="150" cy="175" rx="142" ry="32" fill="url(#halo)" />
    <g stroke="currentColor">
      <ellipse cx="150" cy="175" rx="103" ry="17" opacity=".32" />
      <ellipse cx="150" cy="175" rx="136" ry="26" opacity=".14" />
      <path d="M49 68v16m-8-8h16m180 44v12m-6-6h12M215 17v8m-4-4h8" strokeWidth="2" strokeLinecap="round" />
      <path d="m245 50 4 4-4 4-4-4ZM58 130l3 3-3 3-3-3Z" />
    </g>
    <g stroke="#b0f4fa" strokeWidth="1.25" strokeLinejoin="round">
      <path d="M81 41 126 19q5-2 11-1l75 12q12 2 12 15v88q0 9-8 13l-40 22-95-30Z"
        fill="url(#facet)" />
      <path d="m177 54 44-19q3 3 3 10v88q0 9-8 13l-40 22Z" fill="url(#depth)" opacity=".78" />
      <g transform="matrix(1 .16 0 1 74 38)">
        <rect width="112" height="116" rx="14" fill="url(#facet)" stroke="#e1fff7" />
        <rect x="7" y="7" width="98" height="102" rx="10" fill="#081e22" />
        <rect x="11" y="10" width="91" height="95" rx="9" fill="url(#depth)" />
        <path d="M13 19q0-7 8-7h71L13 88Z" fill="#9af9ef" opacity=".16" />
        <rect x="1" y="21" width="14" height="22" rx="4" fill="url(#facet)" />
        <rect x="1" y="72" width="14" height="22" rx="4" fill="url(#facet)" />
        <circle cx="58" cy="58" r="31" fill="url(#facet)" />
        <circle cx="54" cy="58" r="29" fill="#0a3339" stroke="#ccffea" />
        <circle cx="54" cy="58" r="24" strokeDasharray="1.3 5" strokeWidth="4" />
        <circle cx="54" cy="58" r="17" fill="url(#facet)" />
        <path d="M51 59a6 6 0 1 1 6 0l2 8H49Z" fill="#0a3339" />
      </g>
      <path d="m195 67 20-10m-20 16 20-10m-20 16 20-10" strokeLinecap="round" />
    </g>
  </svg>
}
