import HoverTip from './HoverTip';
import './MiddlemanBadge.css';

// A staffing agency or job board shown as the employer (the server's MiddlemanEmployers.ts): its ad names no other, so the
// scores shown are its own. On the job tile beside the employer's name, and in the job drawer beside "Match Scores".
export type MiddlemanKind = 'agency' | 'board';

const MIDDLEMAN_BADGES: Record<MiddlemanKind, { label: string; tip: string }> = {
  agency: {
    label: 'Staffing agency',
    tip: "Posted by a staffing agency, usually for one of its clients, whom the ad doesn't name. The scores shown are the agency's own.",
  },
  board: {
    label: 'Job board',
    tip: "Posted by a job board for an employer the ad doesn't name. The scores shown are the job board's own.",
  },
};

export default function MiddlemanBadge({ kind, className, tipClassName }: {
  kind?: MiddlemanKind;
  className?: string;
  /** Added to the tip's classes (hover-tip--over-drawer inside the job drawer). */
  tipClassName?: string;
}) {
  const badge = kind ? MIDDLEMAN_BADGES[kind] : undefined;
  if (!badge) return null;
  return (
    <HoverTip
      className={`middleman-badge${className ? ` ${className}` : ''}`}
      tabIndex={0}
      aria-label={`${badge.label}. ${badge.tip}`}
      tip={badge.tip}
      tipClassName={`hover-tip--wide${tipClassName ? ` ${tipClassName}` : ''}`}
    >
      {badge.label}
    </HoverTip>
  );
}
