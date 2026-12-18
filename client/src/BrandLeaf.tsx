import { useId } from 'react'

const LEAF = 'M19.8 4.2C9.6 4 4.4 8.6 4.4 14.2c0 1.6.5 3 1.4 4.1 1.1.9 2.5 1.4 4.1 1.4 6 0 10.1-5.3 9.9-15.5Z'
const MIDRIB = 'M8.2 15.8c1.9-2.5 4-4.5 6.7-6.1'

/** The site's mark (redrawn 2026-12-10, the owner: "The web icon kinda sucks"): one solid white leaf with its midrib cut out, so
 *  the tile behind it shows through; public/favicon.svg is the same leaf on the brand's tile. */
export default function BrandLeaf({ className }: { className?: string }) {
  const mask = useId()
  return (
    <svg className={['brand-leaf', className ?? ''].filter(Boolean).join(' ')} viewBox="0 0 24 24" aria-hidden="true">
      <mask id={mask}>
        <rect width="24" height="24" fill="#fff" />
        <path d={MIDRIB} fill="none" stroke="#000" strokeWidth="1.7" strokeLinecap="round" />
      </mask>
      <path d={LEAF} fill="#fff" mask={`url(#${mask})`} />
      <path d="M4.3 20.2 7 17.2" fill="none" stroke="#fff" strokeWidth="2" strokeLinecap="round" />
    </svg>
  )
}
