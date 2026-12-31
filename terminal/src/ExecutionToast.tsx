import { useLayoutEffect, useRef } from 'react'
import { CheckCircle2, X } from 'lucide-react'
import { price, shares, type Notification } from './market'

export function ExecutionToast({ fill, dismiss }: {
  fill: Notification; dismiss: (id: number) => void
}) {
  const bar = useRef<HTMLDivElement>(null)
  const countdown = useRef<Animation | null>(null)
  const hovered = useRef(false)
  const focused = useRef(false)

  function sync() {
    const animation = countdown.current
    if (hovered.current || focused.current) animation?.pause()
    else animation?.play()
  }

  useLayoutEffect(() => {
    // The bar's timeline is also the dismissal clock. Reduced motion hides the bar.
    const animation = bar.current!.animate([{ transform: 'scaleX(1)' }, { transform: 'scaleX(0)' }],
      { duration: 3000, fill: 'forwards' })
    countdown.current = animation
    sync()
    animation.onfinish = () => dismiss(fill.id)
    return () => {
      animation.onfinish = null
      animation.cancel()
      countdown.current = null
    }
  }, [fill.id, dismiss])

  return <aside className="toast panel" onMouseEnter={() => { hovered.current = true; sync() }}
    onMouseLeave={() => { hovered.current = false; sync() }} onFocus={() => { focused.current = true; sync() }}
    onBlur={() => { focused.current = false; sync() }}>
    <CheckCircle2 className={fill.side === 'Sell' ? 'text-sell' : 'text-buy'} size={20}/>
    <div role="status" aria-atomic="true" className="grow">
      <strong>{fill.symbol} · {fill.count === 1 ? `${fill.side} filled` : `${fill.count} fills`}</strong>
      <div className="muted mt-1 text-xs">{shares(fill.quantity)} shares · Last at ${price(fill.price)}</div>
    </div>
    <button aria-label="Dismiss execution" className="p-2" onClick={() => dismiss(fill.id)}><X size={17}/></button>
    <div className="countdown" ref={bar}/>
  </aside>
}
