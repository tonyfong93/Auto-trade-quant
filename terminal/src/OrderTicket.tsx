import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, LoaderCircle, SlidersHorizontal, Wallet, X } from 'lucide-react'
import { money, price, shares, symbol, type Order, type Side } from './market'
import { reducedMotion } from './OrderBook'

function Switch<T extends string>({ label, options, value, change, disabled }: {
  label: string; options: [T, T]; value: T; change: (option: T) => void; disabled: boolean
}) {
  return <div className="switch" role="group" aria-label={label}>
    <span className="pill" style={{ transform: `translateX(${options.indexOf(value) * 100}%)` }} />
    {options.map(option => <button type="button" key={option} disabled={disabled}
      aria-pressed={option === value} onClick={() => change(option)}>
        {option === 'Buy' ? 'Buy / Long' : option === 'Sell' ? 'Sell / Short' : option}
      </button>)}
  </div>
}

// Only the portfolio total interpolates. Retarget from the last displayed value, never queue frames.
function Pnl({ cents }: { cents: number }) {
  const output = useRef<HTMLSpanElement>(null)
  const current = useRef(cents)
  useEffect(() => {
    const start = performance.now()
    const from = current.current
    let frame: number
    function draw(now: number) {
      const t = reducedMotion.matches ? 1 : Math.min(1, (now - start) / 250)
      const amount = Math.round(from + (cents - from) * (1 - (1 - t) ** 3))
      current.current = amount
      const node = output.current!
      node.textContent = ((amount > 0 ? '+' : '') + money(amount)).padStart(12, '\u2007')
      node.className = amount >= 0 ? 'text-buy' : 'text-sell'
      if (t < 1 && amount !== cents) frame = requestAnimationFrame(draw)
    }
    draw(start)
    return () => cancelAnimationFrame(frame)
  }, [cents])
  return <span ref={output} />
}

export function Position({ position, pnl, working, cancel }: {
  position: number; pnl: number; working: Order[]; cancel: (order: Order) => void
}) {
  return <section className="panel grow">
    <div className="panel-head"><h2><Wallet/>Portfolio</h2><span className="muted text-xs">Paper account</span></div>
    <div className="grid grid-cols-2 gap-2 p-5">
      <div><div className="muted text-xs">{symbol} position</div>
        <div className="mt-1 font-mono text-lg">{shares(position)} sh</div></div>
      <div className="text-right"><div className="muted text-xs">Total P&amp;L</div>
        <div className="mt-1 font-mono text-lg"><Pnl cents={pnl}/></div></div>
    </div>
    <div className="border-t border-line px-5 py-3 text-xs">
      <div className="flex justify-between"><span className="muted">Open limit orders</span>{working.length}</div>
      <div className="h-10 overflow-auto">{working.map((o, i) =>
        <div key={i} className="mt-2 flex items-center justify-between font-mono">
          {o.side} {o.quantity} @ {price(o.limit!)}
          <button className="p-1 hover:text-sell" aria-label={`Cancel ${o.side} order at ${price(o.limit!)}`} onClick={() => cancel(o)}><X size={16}/></button>
        </div>)}</div>
    </div>
  </section>
}

export type Draft = { price: string; kind: 'Limit' | 'Market' }
type Props = {
  draft: Draft; edit: (draft: Draft) => void; bid: number; ask: number;
  execute: (order: Order) => void
}

export function OrderTicket({ draft, edit, bid, ask, execute }: Props) {
  const [side, setSide] = useState<Side>('Buy')
  const [quantity, setQuantity] = useState('25')
  const [status, setStatus] = useState<'idle' | 'submitting' | 'confirmed'>('idle')
  const locked = useRef(false)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => clearTimeout(timer.current), [])
  const busy = status !== 'idle'
  const market = draft.kind === 'Market'
  const cents = market ? (side === 'Buy' ? ask : bid) : Math.round(Number(draft.price) * 100)
  const size = Number(quantity)
  const valid = Number.isInteger(size) && size >= 1 && size <= 100 && cents > 0 && cents <= 10000000

  function submit(event: FormEvent) {
    event.preventDefault()
    if (locked.current || !valid) return
    locked.current = true
    setStatus('submitting')
    const order = { side, quantity: size, limit: market ? null : cents }
    // Simulate an exchange acknowledgement, independent of the animation timeline.
    timer.current = window.setTimeout(() => {
      execute(order)
      setStatus('confirmed')
      timer.current = window.setTimeout(() => {
        locked.current = false
        setStatus('idle')
      }, 800)
    }, 320)
  }

  return <form className="panel ticket" data-side={side} onSubmit={submit}>
    <div className="panel-head"><h2><SlidersHorizontal/>Order ticket</h2><span className="muted font-mono text-xs">{symbol} / USD</span></div>
    <div className="grid gap-3 p-5">
      <Switch<Side> label="Side" options={['Buy', 'Sell']} value={side} change={setSide} disabled={busy}/>
      <Switch<Draft['kind']> label="Order type" options={['Limit', 'Market']} value={draft.kind}
        change={kind => edit({ ...draft, kind })} disabled={busy}/>
      <div className="grid grid-cols-2 gap-3">
        <label>{market ? 'Est. price (USD)' : 'Limit price (USD)'}
          <input type="number" inputMode="decimal" min="0.01" max="100000" step="0.01" required
            value={market ? price(cents) : draft.price} readOnly={market || busy}
            onChange={e => edit({ ...draft, price: e.target.value })}/></label>
        <label>Shares (1–100)
          <input type="number" inputMode="numeric" min="1" max="100" step="1" required
            value={quantity} readOnly={busy} onChange={e => setQuantity(e.target.value)}/></label>
      </div>
      <div className="flex justify-between text-sm"><span className="muted">Estimated value</span>
        <span className="font-mono">{(valid ? money(cents * size) : '—').padStart(12, '\u2007')}</span></div>
      <button className="submit" disabled={busy || !valid} data-status={status} aria-live="polite">
        {status === 'idle' ? `${side} ${symbol}` : status === 'submitting'
          ? <><LoaderCircle className="spinner"/>Submitting</> : <><Check className="check"/>Order confirmed</>}
      </button>
    </div>
  </form>
}
