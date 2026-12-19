// Inline stroke icons (24 px grid). Decorative: pair with a text label or aria-label on the parent control.
import type { ReactNode } from 'react';

function Svg({ children, size = 24, className }: { children: ReactNode; size?: number; className?: string }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={2} strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false" className={className}>
      {children}
    </svg>
  );
}

export const IconHome = ({ size }: { size?: number }) => <Svg size={size}><path d="M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z" /></Svg>;
export const IconPin = ({ size }: { size?: number }) => <Svg size={size}><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></Svg>;
export const IconReport = ({ size }: { size?: number }) => <Svg size={size}><path d="M7 3h7l5 5v13H7z" /><path d="M14 3v5h5M10 13h6M10 17h6" /></Svg>;
export const IconProfile = ({ size }: { size?: number }) => <Svg size={size}><circle cx="12" cy="8" r="4" /><path d="M4 21c1.5-4 4.5-6 8-6s6.5 2 8 6" /></Svg>;
export const IconPhone = ({ size }: { size?: number }) => <Svg size={size}><path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1 1 .4 1.9.7 2.8a2 2 0 0 1-.5 2.1L8 9.9a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.8.7a2 2 0 0 1 1.7 2z" /></Svg>;
export const IconMic = ({ size }: { size?: number }) => <Svg size={size}><rect x="9" y="3" width="6" height="11" rx="3" /><path d="M5 11a7 7 0 0 0 14 0M12 18v3" /></Svg>;
export const IconBack = ({ size }: { size?: number }) => <Svg size={size}><path d="M15 5l-7 7 7 7" /></Svg>;
export const IconChevron = ({ size }: { size?: number }) => <Svg size={size}><path d="M9 5l7 7-7 7" /></Svg>;
export const IconCheck = ({ size }: { size?: number }) => <Svg size={size}><path d="M5 12.5l4.5 4.5L19 7.5" /></Svg>;
export const IconArrow = ({ size }: { size?: number }) => <Svg size={size}><path d="M5 12h14M13 6l6 6-6 6" /></Svg>;
export const IconAmbulance = ({ size }: { size?: number }) => <Svg size={size}><path d="M3 7h11v9H3zM14 10h4l3 3v3h-7" /><circle cx="7" cy="17.5" r="1.5" /><circle cx="17" cy="17.5" r="1.5" /><path d="M8 9v3M6.5 10.5h3" /></Svg>;
export const IconHospital = ({ size }: { size?: number }) => <Svg size={size}><rect x="4" y="4" width="16" height="17" rx="2" /><path d="M12 8v6M9 11h6M10 21v-4h4v4" /></Svg>;
export const IconNavigate = ({ size }: { size?: number }) => <Svg size={size}><path d="M3 11l18-8-8 18-2-8z" /></Svg>;
export const IconLayers = ({ size }: { size?: number }) => <Svg size={size}><path d="M12 3 2 8l10 5 10-5z" /><path d="M2 13l10 5 10-5" /></Svg>;
export const IconShare = ({ size }: { size?: number }) => <Svg size={size}><path d="M12 21s-7-6.2-7-11.5A7 7 0 0 1 19 9.5C19 14.8 12 21 12 21z" /><circle cx="12" cy="9.5" r="2.5" /></Svg>;
export const IconCamera = ({ size }: { size?: number }) => <Svg size={size}><path d="M4 8h3l2-3h6l2 3h3v11H4z" /><circle cx="12" cy="13" r="3.5" /></Svg>;
export const IconNote = ({ size }: { size?: number }) => <Svg size={size}><path d="M6 3h9l3 3v15H6z" /><path d="M9 10h6M9 14h6" /></Svg>;
export const IconTranslate = ({ size }: { size?: number }) => <Svg size={size}><path d="M4 5h9M8.5 3v2M6 5c.6 3 2.6 5.6 5.5 7M11 5c-.6 3-2.6 5.6-5.5 7M13 21l4-9 4 9M14.5 18h5" /></Svg>;
