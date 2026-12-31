import React from 'react'

export function VaultArt() {
  return (
    <svg aria-hidden="true" className="art" viewBox="0 0 420 370" fill="none"
         stroke="#193f37" strokeWidth="2.6" strokeLinejoin="round" strokeLinecap="round">
      <defs>
        <pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse">
          <path d="M0 6 6 0" strokeWidth="1.1" opacity=".35" />
        </pattern>
        <path id="spark" d="M0-14Q1-1 11 0 1 1 0 14-1 1-11 0-1-1 0-14Z" />
      </defs>
      <g strokeWidth="1.3">
        <ellipse cx="208" cy="182" rx="193" ry="77" transform="rotate(-30 208 182)"
                 strokeDasharray="3 7" stroke="#6b9c87"/>
        <use href="#spark" x="64" y="113" fill="#ffce66"/>
        <use href="#spark" x="352" y="220" fill="#fffef4"/>
        <use href="#spark" x="298" y="48" fill="#ffce66"/>
        <circle cx="320" cy="38" r="3" fill="#fff"/>
        <circle cx="55" cy="228" r="4" fill="#fff"/>
      </g>
      <path fill="#96bfa9" stroke="none" d="m49 273 215 54 107-56-170-37z"/>
      <path fill="#245d50" d="m83 164 78-41 177 31-76 47z"/>
      <g transform="matrix(1 .18 0 1 148 68)">
        <path fill="#e99768" d="M0 100V9Q0 3 6 3h58l11 12h99q6 0 6 6v79z"/>
        <rect y="19" width="179" height="94" rx="5" fill="#f5b27a"/>
      </g>
      <g transform="matrix(.98 .23 -.09 .97 166 38)">
        <path fill="#fffdf4" d="M0 144V5q0-5 5-5h101l25 24v120z"/>
        <path fill="#e4e9dd" d="M106 0v24h25z"/>
        <path d="M17 26h46M17 42h94M17 54h82M17 66h88" strokeWidth="3.3" stroke="#719485"/>
        <path d="M76 0h16v36l-8-7-8 7z" fill="#f2a34f"/>
      </g>
      <g transform="matrix(1 .19 0 1 122 98)">
        <path d="M0 92V18q0-6 6-6h93l14-12h57q6 0 6 6v86z" fill="#edb745"/>
        <rect y="20" width="176" height="90" rx="6" fill="#ffda74"/>
        <path d="M11 28h154" stroke="#fff0ae"/>
      </g>
      <g transform="matrix(1 .19 0 1 103 137)">
        <rect width="171" height="78" rx="6" fill="#fffdf4"/>
        <path d="M16 16h60m-60 11h106" stroke="#90ac9f" strokeWidth="4"/>
        <path d="M126 4v-10c0-10 15-10 15 0v22c0 7-10 7-10 0V1" strokeWidth="3"/>
      </g>
      <path fill="#32816b" d="m262 199 76-45v105l-76 46z"/>
      <path fill="url(#hatch)" d="m262 199 76-45v105l-76 46z"/>
      <path fill="#173e36" d="m280 224 39-23v12l-39 23z"/>
      <g transform="matrix(1 .19 0 1 83 164)">
        <rect width="179" height="107" rx="3" fill="#77ba9d"/>
        <path d="M0 16h179" stroke="#245d50"/>
        <rect x="-4" y="-4" width="187" height="15" rx="3" fill="#abe0be"/>
        <rect x="53" y="40" width="78" height="41" rx="6" fill="#32816b"/>
        <rect x="51" y="36" width="78" height="41" rx="6" fill="#fff8dc"/>
        <circle cx="60" cy="56" r="2" fill="#193f37" stroke="none"/>
        <circle cx="120" cy="56" r="2" fill="#193f37" stroke="none"/>
        <path d="M84 55v-5a6 6 0 0 1 12 0v5"/>
        <rect x="80" y="54" width="20" height="15" rx="2.5" fill="#ffd06d"/>
        <path d="M90 60v3"/>
      </g>
      <path fill="#4b997e" d="m266 194 75-45v15l-75 45z"/>
      <path d="M96 91 85 79m20 6-2-14m-17 31-14-3" strokeWidth="3"/>
      <use href="#spark" x="316" y="305" fill="#ffce66" strokeWidth="1.6"/>
    </svg>
  )
}
