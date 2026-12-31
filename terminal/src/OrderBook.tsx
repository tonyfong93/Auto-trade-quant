import { memo, useLayoutEffect, useRef } from 'react'
import { ArrowDown, ArrowUp, Layers3 } from 'lucide-react'
import { type Book, type Level, price, priorClose, shares, symbol } from './market'

const ease = 'cubic-bezier(0.16, 1, 0.3, 1)'
export const reducedMotion = window.matchMedia('(prefers-reduced-motion: reduce)')

// Reuse one overlay per slot. Cancel before starting the next flash, even on reversals.
function fade(el: HTMLElement, duration: number) {
  if (!reducedMotion.matches) return el.animate([{ opacity: 1 }, { opacity: 0 }], { duration, easing: ease })
}

function Tick({ value }: { value: number }) {
  const previous = useRef(value)
  const flash = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const el = flash.current!
    if (previous.current === value) return
    el.dataset.direction = value > previous.current ? 'up' : 'down'
    previous.current = value
    const animation = fade(el, 180)
    return () => animation?.cancel()
  }, [value])
  return <span className="relative inline-block px-1">
    {price(value)}<span ref={flash} className="flash" aria-hidden="true">{price(value)}</span>
  </span>
}

export function Ticker({ last, high, low }: { last: number; high: number; low: number }) {
  const change = last - priorClose
  const Arrow = change >= 0 ? ArrowUp : ArrowDown
  return <section className="panel flex flex-wrap items-center gap-x-7 gap-y-3 px-5 py-4" aria-label="Market summary">
    <div className="flex items-center gap-3">
      <div className="grid size-10 place-items-center rounded-xl bg-lime-400/10 font-bold text-lime-300">NV</div>
      <div><h1 className="text-xl font-bold leading-tight">{symbol}</h1><div className="muted text-xs">NVIDIA Corp.</div></div>
    </div>
    <div className="flex items-center gap-2">
      <span className="font-mono text-3xl font-semibold" aria-label="Last trade"><Tick value={last} /></span>
      <span className={`flex items-center font-mono ${change >= 0 ? 'text-buy' : 'text-sell'}`}>
        <Arrow size={15}/>{Math.abs(change / priorClose * 100).toFixed(2)}%
      </span>
    </div>
    <dl className="flex grow justify-between gap-4 sm:justify-end sm:gap-10">
      {Object.entries({ 'Prev close': priorClose, 'Session high': high, 'Session low': low }).map(([label, value]) =>
        <div key={label}><dt className="muted text-xs">{label}</dt><dd className="mt-1 font-mono">{price(value)}</dd></div>)}
    </dl>
  </section>
}

type Pick = (value: number) => void
const Row = memo(function Row({ level, max, ask, onPick }: {
  level: Level; max: number; ask: boolean; onPick: Pick
}) {
  const pulse = useRef<HTMLSpanElement>(null)
  const pulseAnimation = useRef<Animation | undefined>(undefined)
  return <button type="button" className="book-row book-grid" onClick={() => {
    onPick(level.price)
    pulseAnimation.current?.cancel()
    pulseAnimation.current = fade(pulse.current!, 120)
  }} aria-label={`Use ${ask ? 'ask' : 'bid'} ${price(level.price)}, ${level.size} shares`}>
    <span className={`depth ${ask ? 'bg-rose-500/12' : 'bg-emerald-500/12'}`}
      style={{ transform: `scaleX(${level.total / max})` }} />
    <span className="absolute inset-0 bg-white/15 opacity-0" ref={pulse} />
    <span className={ask ? 'text-sell' : 'text-buy'}><Tick value={level.price} /></span>
    <span>{shares(level.size).padStart(5, '\u2007')}</span>
    <span className="text-slate-300">{shares(level.total).padStart(6, '\u2007')}</span>
  </button>
})

export function OrderBook({ book, onPick }: { book: Book; onPick: Pick }) {
  const { asks, bids } = book
  const max = Math.max(asks.at(-1)!.total, bids.at(-1)!.total)
  const render = (levels: Level[], ask: boolean) => levels.map((level, index) =>
    <Row key={index} level={level} max={max} ask={ask} onPick={onPick} />)
  return <section className="panel overflow-hidden" aria-label="Order book">
    <div className="panel-head"><h2><Layers3/>Order book</h2><span className="muted text-xs">Click a price to fill</span></div>
    <div className="book-grid muted py-2 text-xs"><span className="pl-1">Price (USD)</span><span>Shares</span><span>Cumulative</span></div>
    {render([...asks].reverse(), true)}
    <div className="my-1 flex items-center justify-between border-y border-line bg-white/[.025] px-5 py-2 text-xs">
      <span className="text-sell">Ask ↑</span><span>Spread <b className="ml-1 font-mono">${price(asks[0].price - bids[0].price)}</b></span><span className="text-buy">Bid ↓</span>
    </div>
    {render(bids, false)}
    <div className="h-2" />
  </section>
}
