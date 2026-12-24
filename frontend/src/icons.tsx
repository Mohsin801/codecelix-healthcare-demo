import type { SVGProps } from 'react'

/** Small line icons drawn for this project, so no icon package is needed. */
const PATHS = {
  chat: 'M4 6.5A2.5 2.5 0 0 1 6.5 4h11A2.5 2.5 0 0 1 20 6.5v7a2.5 2.5 0 0 1-2.5 2.5H11l-4.5 4v-4A2.5 2.5 0 0 1 4 13.5z',
  close: 'M6 6l12 12M18 6L6 18',
  send: 'M5 12h13M12.5 6l6 6-6 6',
  question: 'M9.2 9.2a2.9 2.9 0 1 1 4.3 2.5c-1 .6-1.5 1.1-1.5 2.3M12 17.3v.1',
  restart: 'M5 12a7 7 0 1 0 2.3-5.2M5 4.5V8h3.5',
  phone:
    'M7 4h2.5l1.3 3.8-1.9 1.4a11 11 0 0 0 5.9 5.9l1.4-1.9L20 14.5V17a3 3 0 0 1-3 3A13 13 0 0 1 4 7a3 3 0 0 1 3-3z',
  check: 'M5 12.5l4.5 4.5L19 7.5',
  clock: 'M12 7.5V12l3 2M12 4a8 8 0 1 0 0 16 8 8 0 0 0 0-16z',
  alert: 'M12 8.5v4.5M12 16.3v.1M12 4L3 19.5h18z',
  bell: 'M6 16.5V11a6 6 0 0 1 12 0v5.5l1.5 1.5h-15zM10 20.5h4',
  person: 'M12 12a3.7 3.7 0 1 0 0-7.4 3.7 3.7 0 0 0 0 7.4zM5 19.5c.8-3.3 3.5-5 7-5s6.2 1.7 7 5',
  offline: 'M4 4l16 16M8.5 15.5a5 5 0 0 1 5.8-.9M5.5 12.3a9 9 0 0 1 3.6-2.1M12.5 9.6a9 9 0 0 1 6 2.7M12 19v.1',
  copy: 'M9 9h10v10H9zM15 9V5H5v10h4',
  pin: 'M12 20.5s6.5-5.7 6.5-10.5a6.5 6.5 0 0 0-13 0c0 4.8 6.5 10.5 6.5 10.5zM12 12a2 2 0 1 0 0-4 2 2 0 0 0 0 4z',
  general: 'M7 4v5a4 4 0 0 0 8 0V4M11 13v2.5a4 4 0 0 0 8 0V14M19 14a1.7 1.7 0 1 0 0-3.4 1.7 1.7 0 0 0 0 3.4z',
  dental:
    'M12 6.5C10.5 5 6 3.8 5 7.5c-.8 3 1 5 1.5 7.5.4 2.2.6 5 2 5 1.6 0 1.3-5 3.5-5s1.9 5 3.5 5c1.4 0 1.6-2.8 2-5 .5-2.5 2.3-4.5 1.5-7.5-1-3.7-5.5-2.5-7-1z',
  dermatology: 'M12 4c3.5 4.2 5.5 7 5.5 10a5.5 5.5 0 0 1-11 0c0-3 2-5.8 5.5-10zM9.5 14.5a2.5 2.5 0 0 0 2.5 2.5',
  cosmetic: 'M12 4l1.8 5.2L19 11l-5.2 1.8L12 18l-1.8-5.2L5 11l5.2-1.8zM18.5 16v4M16.5 18h4',
  pediatrics:
    'M12 5a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM9.5 11v.1M14.5 11v.1M9.5 14.5c1.5 1.3 3.5 1.3 5 0M12 5c0-1.5 1.5-2 2.5-1.5',
}

export type IconName = keyof typeof PATHS
export const isIcon = (name: string): name is IconName => name in PATHS

export function Icon({ name, ...props }: { name: IconName } & SVGProps<SVGSVGElement>) {
  return (
    <svg
      viewBox="0 0 24 24"
      width="20"
      height="20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      {...props}
    >
      <path d={PATHS[name]} />
    </svg>
  )
}
