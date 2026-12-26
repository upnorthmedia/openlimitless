/** Drawings from Lucide. icon-licenses.txt has their notices, and the build copies it beside the script. */

const fifteen = (
  <text
    x="12"
    y="14.75"
    font-size="7.5"
    font-weight="600"
    text-anchor="middle"
    fill="currentColor"
    stroke="none"
  >
    15
  </text>
);

const drawings = {
  alert: (
    <path d="m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3M12 9v4M12 17h.01" />
  ),
  ask: (
    <path d="M2.992 16.342a2 2 0 0 1 .094 1.167l-1.065 3.29a1 1 0 0 0 1.236 1.168l3.413-.998a2 2 0 0 1 1.099.092 10 10 0 1 0-4.777-4.719M9 9.5a3 2.5 0 0 1 6 0c0 2-2 2-3 3.5M12 17h.01" />
  ),
  audio: <path d="M2 10v3M6 6v11M10 3v18M14 8v7M18 5v13M22 10v3" />,
  back: (
    <>
      <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8M3 3v5h5" />
      {fifteen}
    </>
  ),
  clock: (
    <>
      <circle cx="12" cy="12" r="10" />
      <path d="M12 6v6l4 2" />
    </>
  ),
  down: <path d="m6 9 6 6 6-6" />,
  forward: (
    <>
      <path d="M21 12a9 9 0 1 1-9-9c2.52 0 4.93 1 6.74 2.74L21 8M21 3v5h-5" />
      {fifteen}
    </>
  ),
  left: <path d="m15 18-6-6 6-6" />,
  lock: (
    <>
      <rect width="18" height="11" x="3" y="11" rx="2" />
      <path d="M7 11V7a5 5 0 0 1 10 0v4" />
    </>
  ),
  pause: (
    <>
      <rect x="14" y="3" width="5" height="18" rx="1" />
      <rect x="5" y="3" width="5" height="18" rx="1" />
    </>
  ),
  play: <path d="M5 5a2 2 0 0 1 3.008-1.728l11.997 6.998a2 2 0 0 1 .003 3.458l-12 7A2 2 0 0 1 5 19z" />,
  right: <path d="m9 18 6-6-6-6" />,
  search: (
    <>
      <path d="m21 21-4.34-4.34" />
      <circle cx="11" cy="11" r="8" />
    </>
  ),
};

export type IconName = keyof typeof drawings;

/** Always beside words, or in a button that has a label. */
export function Icon({ name }: { name: IconName }) {
  return (
    <svg class="icon" viewBox="0 0 24 24" aria-hidden="true">
      {drawings[name]}
    </svg>
  );
}

/** The pendant, from design/logo/mark-small-one-color.svg. */
export function Mark() {
  return (
    <svg class="logo" viewBox="0 0 256 256" aria-hidden="true">
      <path
        d="M74 137C54 107 38 107 38 73C38 50 83 30 128 30S218 50 218 73C218 107 202 107 182 137"
        fill="none"
        stroke="currentColor"
        stroke-width="40"
        stroke-linecap="round"
      />
      <circle fill="currentColor" cx="128" cy="206" r="48" />
    </svg>
  );
}
