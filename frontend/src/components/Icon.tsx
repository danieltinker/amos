// Line icons on a 24 px grid. Decorative by default; pass `label` when the icon carries meaning alone.
const PATHS = {
  inbox: 'M3 13h5l1.5 3h5L16 13h5 M5.5 5h13L21 13v6H3v-6z',
  users: 'M16 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-5A3.5 3.5 0 0 0 4 18.5V20 M10 11.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7 M20 20v-1.5a3.5 3.5 0 0 0-2.5-3.35 M15.5 4.65a3.5 3.5 0 0 1 0 6.7',
  settings: 'M4 7h9 M17 7h3 M4 17h3 M11 17h9 M15 9.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5 M9 19.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5',
  plus: 'M12 5v14 M5 12h14',
  upload: 'M12 15V4 M7.5 8.5 12 4l4.5 4.5 M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
  mail: 'M3.5 6h17v12h-17z M4 6.5l8 6.5 8-6.5',
  whatsapp: 'M4 20l1.3-4.2A8 8 0 1 1 8.4 18.8z M9 9.5c0 3 2.5 5.5 5.5 5.5l1-1.5-2-1-1 .8a4 4 0 0 1-1.8-1.8l.8-1-1-2z',
  paper: 'M7 3h7l4 4v14H7z M14 3v4h4 M10 12h5 M10 16h5',
  phone: 'M8 3h8a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1z M11 18h2',
  file: 'M14 3H7a1 1 0 0 0-1 1v16a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V7z M14 3v4h4',
  folder: 'M3.5 6.5a1 1 0 0 1 1-1h5l2 2h8a1 1 0 0 1 1 1v9.5a1 1 0 0 1-1 1h-15a1 1 0 0 1-1-1z',
  check: 'M5 12.5l4.2 4.2L19 7',
  checkCircle: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M8 12.3l2.7 2.7L16 9.7',
  circle: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  clock: 'M12 7.5V12l3 2 M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0',
  arrowDown: 'M12 4v12 M7 11l5 5 5-5 M5 20h14',
  close: 'M6 6l12 12 M18 6 6 18',
  alert: 'M12 4 2.8 19.5h18.4z M12 10v4 M12 17v.5',
  info: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 11v5 M12 8v.5',
  search: 'M20 20l-4.5-4.5 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0',
  chevron: 'M15 6l-6 6 6 6',
  chevronDown: 'M6 9l6 6 6-6',
  back: 'M9 6l6 6-6 6',
  logout: 'M14 4h5v16h-5 M10 12H3 M6.5 8.5 3 12l3.5 3.5',
  zoomIn: 'M20 20l-4.5-4.5 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0 M10.5 7.5v6 M7.5 10.5h6',
  zoomOut: 'M20 20l-4.5-4.5 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0 M7.5 10.5h6',
  edit: 'M4 20h4L19 9l-4-4L4 16z M13.5 6.5l4 4',
  userPlus: 'M14 20v-1.5a3.5 3.5 0 0 0-3.5-3.5h-4A3.5 3.5 0 0 0 3 18.5V20 M8.5 11.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7 M19 8v6 M16 11h6',
  link: 'M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1.2 1.2 M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1.2-1.2',
  shield: 'M12 3l7.5 3v5.5c0 4.5-3.2 8-7.5 9.5-4.3-1.5-7.5-5-7.5-9.5V6z',
  history: 'M3.5 12a8.5 8.5 0 1 0 2.5-6 M3.5 4v4h4 M12 8v4.5l3 1.5',
  list: 'M9 6h11 M9 12h11 M9 18h11 M4.5 6h.5 M4.5 12h.5 M4.5 18h.5',
  key: 'M14.5 9.5a4.5 4.5 0 1 0-3.2 4.3L13 15.5h2v2h2v2h3v-3l-5.2-5.2a4.5 4.5 0 0 0-.3-1.8z',
  refresh: 'M19.5 12a7.5 7.5 0 0 1-13 5.1 M4.5 12a7.5 7.5 0 0 1 13-5.1 M17.5 3v4h-4 M6.5 21v-4h4',
  camera: 'M4 8h3.5L9 5.5h6L16.5 8H20v11H4z M15.5 13a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0',
  minus: 'M5 12h14',
  test: 'M9 3h6 M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3 M7.5 14h9',
  flag: 'M5 21V4 M5 4h11l-2 4 2 4H5',
  chart: 'M4 20h16 M7 16v-5 M12 16V7 M17 16v-8',
  download: 'M12 4v11 M7.5 10.5 12 15l4.5-4.5 M4 15v4a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-4',
  note: 'M5 4h14v11l-5 5H5z M14 20v-5h5 M8.5 9h7 M8.5 12.5h4',
  question: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M9.5 9.5a2.5 2.5 0 1 1 3.3 2.4c-.5.2-.8.6-.8 1.1v.5 M12 16.5v.5',
} as const;

export type IconName = keyof typeof PATHS;

interface IconProps {
  name: IconName;
  size?: number;
  label?: string;
}

export function Icon({ name, size = 20, label }: IconProps) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinecap="round"
      strokeLinejoin="round"
      role={label ? 'img' : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      focusable="false"
    >
      <path d={PATHS[name]} />
    </svg>
  );
}
