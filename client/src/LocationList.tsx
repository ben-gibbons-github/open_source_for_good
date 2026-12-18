// A location shown with at most six places, and "Show all" for the rest (the owner, 2026-12-10: long lists "take up huge amounts
// of screen space"). The button doesn't open the tile it sits on.
import { useState } from 'react'
import './ReadMore.css'
import { placesIn } from './locationPlaces'

const LIMIT = 6

export default function LocationList({ text }: { text: string }) {
  const [openFor, setOpenFor] = useState<string | null>(null)
  const { places, separator } = placesIn(text)
  if (places.length <= LIMIT) return <>{text}</>
  const open = openFor === text
  return (
    <>
      {open ? text : `${places.slice(0, LIMIT).join(separator)}…`}{' '}
      <button
        type="button"
        className="read-more__toggle read-more__toggle--inline"
        aria-expanded={open}
        onClick={(event) => { event.preventDefault(); event.stopPropagation(); setOpenFor(open ? null : text) }}
        onKeyDown={(event) => event.stopPropagation()}
      >
        {open ? 'Show less' : 'Show all'}
      </button>
    </>
  )
}
