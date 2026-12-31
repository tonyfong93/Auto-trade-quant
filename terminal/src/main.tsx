import { StrictMode, useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity } from 'lucide-react'
import { initial, nextBook, price, reducer } from './market'
import { OrderBook, Ticker } from './OrderBook'
import { OrderTicket, Position, type Draft } from './OrderTicket'
import { ExecutionToast } from './ExecutionToast'
import './styles.css'

function Terminal() {
  const [state, dispatch] = useReducer(reducer, initial)
  const [fast, setFast] = useState(false)
  const { book, notification } = state
  const feed = useRef(book)
  const [draft, edit] = useState<Draft>({ kind: 'Limit', price: price(book.asks[0].price) })
  const pick = useCallback((cents: number) => edit({ kind: 'Limit', price: price(cents) }), [])
  const dismiss = useCallback((id: number) => dispatch({ type: 'dismiss', id }), [])

  useEffect(() => {
    const timer = window.setInterval(() => {
      feed.current = nextBook(feed.current)
      dispatch({ type: 'tick', book: feed.current })
    }, fast ? 100 : 1000)
    return () => clearInterval(timer)
  }, [fast])

  return <main className="mx-auto grid max-w-[1120px] gap-3 p-3 sm:p-5">
    <header className="flex flex-wrap items-center justify-between gap-3 pb-1">
      <div className="flex items-center gap-2">
        <span className="brand-mark" aria-hidden="true"/>
        <strong className="text-lg tracking-tight">AutoTrade <span className="text-signal">Quant</span></strong>
        <span className="ml-1 rounded border border-amber-300/20 bg-amber-300/5 px-2 py-1 text-[10px] font-bold tracking-widest text-amber-300">PAPER</span>
      </div>
      <button className="feed-switch" role="switch" aria-checked={fast} onClick={() => setFast(!fast)}>
        <Activity size={16}/> Simulate High-Frequency Market (10 ticks/sec)<span className="toggle" />
      </button>
    </header>
    <Ticker last={book.last} high={state.high} low={state.low}/>
    <div className="grid items-start gap-3 md:grid-cols-[1.15fr_1fr]">
      <OrderBook book={book} onPick={pick}/>
      <div className="flex min-w-0 flex-col gap-3 self-stretch">
        <OrderTicket draft={draft} edit={edit} bid={book.bids[0].price} ask={book.asks[0].price}
          execute={order => dispatch({ type: 'submit', order })}/>
        <Position position={state.position} pnl={state.cash + state.position * book.last}
          working={state.working} cancel={order => dispatch({ type: 'cancel', order })}/>
      </div>
    </div>
    <footer className="muted flex flex-wrap justify-between gap-1 text-xs">
      <span>Simulated quotes and fills · USD</span>
      <span className="font-mono">{state.fills} fills · {fast ? '10 ticks/sec' : '\u20071 tick/sec\u2007'}</span>
    </footer>
    {notification && <ExecutionToast fill={notification} dismiss={dismiss}/>}
  </main>
}

createRoot(document.getElementById('root')!).render(<StrictMode><Terminal/></StrictMode>)
