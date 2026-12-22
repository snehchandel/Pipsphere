/** Small vector PIP mark (spherical body, mast + ball tip, visor, pill eyes) in the brand tokens, so it flips with
    the theme (docs/BRAND.md §5). The sidebar passes fixed colours: it sits on a white disc there. */
export function PipMark({ size = 28, ink = "var(--color-ink)", face = "var(--color-surface)" }: {
  size?: number; ink?: string; face?: string;
}) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="Pipsphere">
      <line x1="15" y1="10" x2="11" y2="3" stroke={ink} strokeWidth="2" strokeLinecap="round" />
      <circle cx="11" cy="3.5" r="2.6" fill="var(--color-accent)" stroke={ink} strokeWidth="1.4" />
      <ellipse cx="20" cy="23" rx="15" ry="13" fill={face} stroke={ink} strokeWidth="2.4" />
      <rect x="9.5" y="16.5" width="21" height="12" rx="4.5" fill={ink} />
      <rect x="14" y="19" width="3.2" height="7" rx="1.6" fill={face} />
      <rect x="22.8" y="19" width="3.2" height="7" rx="1.6" fill={face} />
    </svg>
  );
}
