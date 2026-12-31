export const symbol = 'NVDA'
export const priorClose = 18136
export type Side = 'Buy' | 'Sell'
export type Order = { side: Side; quantity: number; limit: number | null }
export type Level = { price: number; size: number; total: number }
export type Book = { last: number; bids: Level[]; asks: Level[] }
export type Notification = {
  id: number; symbol: string; count: number; quantity: number; price: number; side: Side | 'Mixed'
}

// Keep prices and cash in integer cents. The ticket is capped at top-of-book size.
export const price = (cents: number) => (cents / 100).toFixed(2)
const integer = new Intl.NumberFormat('en-US')
export const shares = (n: number) => integer.format(n)
const dollars = new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD' })
export const money = (cents: number) => dollars.format(cents / 100)

function ladder(best: number, step: number, previous?: Level[]): Level[] {
  let total = 0
  return Array.from({ length: 8 }, (_, i) => {
    const old = previous?.[i]
    const size = old && Math.random() < 0.72 ? old.size : 100 + Math.floor(Math.random() ** 2 * 1850)
    total += size
    return { price: best + i * step, size, total }
  })
}

export function nextBook(book?: Book): Book {
  const move = Math.round((Math.random() - 0.5) * 6)
  const bid = book ? Math.max(8, book.bids[0].price + move) : 18471
  const ask = bid + (Math.random() < 0.85 ? 1 : 2)
  return {
    last: Math.random() < 0.5 ? bid : ask,
    bids: ladder(bid, -1, book?.bids), asks: ladder(ask, 1, book?.asks),
  }
}

type State = {
  book: Book; position: number; cash: number; working: Order[];
  notification: Notification | null; fills: number; high: number; low: number
}
export const initial: State = {
  book: nextBook(), position: 50, cash: -50 * 18216, working: [],
  notification: null, fills: 0, high: 18604, low: 18092,
}
type Action =
  | { type: 'tick'; book: Book }
  | { type: 'submit'; order: Order }
  | { type: 'cancel'; order: Order }
  | { type: 'dismiss'; id: number }

export function reducer(state: State, action: Action): State {
  if (action.type === 'dismiss') {
    return state.notification?.id === action.id ? { ...state, notification: null } : state
  }
  if (action.type === 'cancel') {
    return { ...state, working: state.working.filter(o => o !== action.order) }
  }
  const book = action.type === 'tick' ? action.book : state.book
  const orders = action.type === 'submit' ? [...state.working, action.order] : state.working
  const next = { ...state, book, high: Math.max(state.high, book.last), low: Math.min(state.low, book.last) }
  if (!orders.length) return next
  // A simulated quote fills each marketable order at the opposite best price.
  next.working = orders.filter(({ side, quantity, limit }) => {
    const buy = side === 'Buy'
    const execution = buy ? book.asks[0].price : book.bids[0].price
    if (limit !== null && (buy ? limit < execution : limit > execution)) return true
    const signed = buy ? quantity : -quantity
    next.position += signed
    next.cash -= signed * execution
    const group = next.notification?.symbol === symbol ? next.notification : null
    next.notification = {
      id: ++next.fills, symbol, count: (group?.count ?? 0) + 1,
      quantity: (group?.quantity ?? 0) + quantity, price: execution,
      side: group && group.side !== side ? 'Mixed' : side,
    }
    return false
  })
  return next
}
