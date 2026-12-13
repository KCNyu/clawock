/**
 * The Workbench's data channels: cached-first reads with the host's poll
 * cadence, one channel per surface (queue, balances, frozen stats). They are
 * plain hooks owned by the page; no module-level cache and no store for
 * business data, so a plugin reload cannot leave a stale reader behind.
 */
import type { Translate } from './base.ts'
import { useRef, useState, useEffect } from './base.ts'
import { balanceRows } from '../panel.ts'
import type { BalancesResult, TaskQueueResult, TaskStats } from '../types.ts'
import type { BalancesInjected, TaskQueueInjected } from './injection.ts'

/** How often the rail's badge is checked while no reading is on screen (see `useProviderBalances`). */
export const BALANCE_BADGE_MS = 15 * 60000

/** The poll interval for a surface: the host's cadence while its numbers are read, the badge's otherwise. */
export function _balanceCadence(reading: boolean, refreshMs: number | undefined): number {
  const host = Math.max(60000, refreshMs ?? 60000)
  return reading ? host : Math.max(BALANCE_BADGE_MS, host)
}

/**
 * The balance channel every surface shares: cached-first state, the mount
 * fetch, the refreshMs poll, the #870 refresh flash and the pinned headline.
 * Lifted out of the header chip verbatim so the sidebar button and the
 * global panel keep exactly its behaviour. `pollKey` re-arms the fetch the
 * way the chip's `sessionId` dependency did; root-scoped surfaces pass a
 * constant. A registration that supplies `subscribeBalances` also hears
 * answers fetched by its sibling surface (the panel's manual refresh updates
 * the foot button at once).
 *
 * `reading` is whether a number is on screen for someone to read. A surface
 * that prints the readings (the folded lines, the open panel, the header chip)
 * keeps them current at the host's cadence. The 56px rail prints none — one
 * glyph and a threshold badge — so it only keeps the badge honest, at
 * `BALANCE_BADGE_MS`: on a phone the rail is on screen for as long as the page
 * is, and polling it every minute read all four providers 480 times in eight
 * hours nobody opened the panel (measured, 2026-10-11). Becoming read (the
 * panel opens, the sidebar widens) reads at once, so what is looked at is the
 * host's current answer rather than the badge's last one.
 */

export function useBalanceData(props: BalancesInjected & { t: Translate }, pollKey: string, reading: boolean) {
  const mountedRef = useRef(true)
  // When the last answer arrived (any surface's), and whether the previous render was read:
  // together they turn "became read" into one fetch, and only when the answer on hand is
  // older than the host would serve anyway.
  const answeredAtRef = useRef(0)
  const wasReadingRef = useRef(reading)
  // `error` is why the last fetch never answered (transport/RPC failure — a
  // provider's own failure arrives inside `result` as a stale/failed row).
  // Without it a cold panel whose fetch failed kept saying 正在读取 forever,
  // and a warm one silently kept its old numbers (#1553).
  const [data, setData] = useState<{ result: BalancesResult | null; loading: boolean; error: string | null }>(
    () => ({ result: props.cachedBalances(), loading: false, error: null }),
  )
  const [flash, setFlash] = useState<'ok' | 'same' | null>(null)
  const flashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  const runBalances = (force: boolean): void => {
    props.fetchBalances(force).then((result) => {
      if (!mountedRef.current) return
      answeredAtRef.current = Date.now()
      setData({ result, loading: false, error: null })
      if (force) {
        // #870 语义:拉到新数据 → ✓(品牌色),命中缓存 → ↻ 变绿,1.2s 回落。
        setFlash(result.providers.some((p) => p.result.status === 'fresh') ? 'ok' : 'same')
        if (flashTimerRef.current !== null) clearTimeout(flashTimerRef.current)
        flashTimerRef.current = setTimeout(() => { setFlash(null) }, 1200)
      }
    }, (err: unknown) => {
      if (!mountedRef.current) return
      const error = (err instanceof Error ? err.message : String(err)) || props.t('balance.unknownError')
      setData((current) => ({ ...current, loading: false, error }))
    })
  }

  useEffect(() => {
    mountedRef.current = true
    runBalances(false)
    const unsubscribe = props.subscribeBalances === undefined
      ? null
      : props.subscribeBalances((result) => {
        if (!mountedRef.current) return
        answeredAtRef.current = Date.now()
        setData((current) => ({ ...current, result, error: null }))
      })
    return () => {
      mountedRef.current = false
      if (unsubscribe !== null) unsubscribe()
      if (flashTimerRef.current !== null) clearTimeout(flashTimerRef.current)
    }
  }, [pollKey])

  useEffect(() => {
    const intervalMs = _balanceCadence(reading, data.result?.refreshMs)
    // Hidden tabs do not poll; on return the host's per-provider TTL decides whether a fetch
    // happens at all (non-forced), so coming back never refreshes every provider at once.
    const visible = (): boolean => typeof document === 'undefined' || document.visibilityState === 'visible'
    // Became read: fetch now unless the answer on hand is as young as a poll would leave it —
    // opening and closing the panel repeatedly costs one request per host window, not one each.
    if (reading && !wasReadingRef.current && Date.now() - answeredAtRef.current >= _balanceCadence(true, data.result?.refreshMs)) {
      setData((current) => ({ ...current, loading: true }))
      runBalances(false)
    }
    wasReadingRef.current = reading
    let hiddenSince = 0
    const timer = setInterval(() => { if (visible()) runBalances(false) }, intervalMs)
    const onVisibility = (): void => {
      if (!visible()) { hiddenSince = Date.now(); return }
      if (hiddenSince !== 0 && Date.now() - hiddenSince >= intervalMs) runBalances(false)
      hiddenSince = 0
    }
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisibility)
    return () => {
      clearInterval(timer)
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisibility)
    }
  }, [data.result?.refreshMs, pollKey, reading])

  const refresh = (): void => {
    setData((current) => ({ ...current, loading: true }))
    runBalances(true)
  }
  return { data, flash, refresh }
}

/** The read side every allowance surface shares: cached-first rows, poll, manual refresh. */
export function useProviderReadings(props: BalancesInjected & { t: Translate }, pollKey: string, reading = true) {
  const core = useBalanceData(props, pollKey, reading)
  const rows = balanceRows(core.data.result, props.t, Date.now())
  return { ...core, rows }
}

export function useTaskQueue(props: TaskQueueInjected & { t: Translate }) {
  const mountedRef = useRef(true)
  const [data, setData] = useState<{ result: TaskQueueResult | null; loading: boolean; error: string | null }>(
    () => ({ result: props.cachedTaskQueue(), loading: false, error: null }),
  )
  const read = (force: boolean): void => {
    props.fetchTaskQueue(force).then((result) => {
      if (mountedRef.current) setData({ result, loading: false, error: null })
    }, (err: unknown) => {
      if (!mountedRef.current) return
      const error = (err instanceof Error ? err.message : String(err)) || props.t('balance.unknownError')
      setData((current) => ({ ...current, loading: false, error }))
    })
  }
  useEffect(() => {
    mountedRef.current = true
    read(false)
    return () => { mountedRef.current = false }
  }, [])
  useEffect(() => {
    // Not visible, not polled (C12): a hidden tab skips its ticks, and coming back reads once
    // through the host's 5s TTL instead of catching up on every tick it missed.
    const visible = (): boolean => typeof document === 'undefined' || document.visibilityState === 'visible'
    const timer = setInterval(() => { if (visible()) read(false) }, Math.max(5000, data.result?.refreshMs ?? 15000))
    const onVisible = (): void => { if (visible()) read(false) }
    if (typeof document !== 'undefined') document.addEventListener('visibilitychange', onVisible)
    return () => {
      clearInterval(timer)
      if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisible)
    }
  }, [data.result?.refreshMs])
  const refresh = (): void => {
    setData((current) => ({ ...current, loading: true }))
    read(true)
  }
  return { data, refresh }
}

/** The chip's stats window: last seven local days, today included (task_queue_ops.py summary). */
export const STATS_DAYS = 7

/**
 * The stats read: fired once when the panel opens, never on the queue's 15s poll.
 * A late answer after the panel closed is dropped (the request counter); a host
 * without the taskStats method has no card.
 */
export function useTaskStats(props: TaskQueueInjected & { t: Translate }, open: boolean): {
  data: TaskStats | null
  loading: boolean
  error: string | null
  refresh: () => void
} {
  const [state, setState] = useState<{ data: TaskStats | null; loading: boolean; error: string | null }>(
    () => ({ data: null, loading: false, error: null }),
  )
  const request = useRef(0)
  // The effect below runs once per open in React (deps [open]); the test renderer
  // replays effects on every render, so guard the one-shot read explicitly too.
  const fetchedForOpen = useRef(false)
  const read = (): void => {
    if (!open || props.fetchTaskStats === undefined) return
    const id = request.current + 1
    request.current = id
    setState((current) => ({ ...current, loading: true, error: null }))
    props.fetchTaskStats({ days: STATS_DAYS, since: null, patrol: false }).then((data) => {
      if (request.current !== id) return
      setState({ data, loading: false, error: null })
    }, (err: unknown) => {
      if (request.current !== id) return
      const message = (err instanceof Error ? err.message : String(err)) || props.t('balance.unknownError')
      setState({ data: null, loading: false, error: message })
    })
  }
  useEffect(() => {
    if (!open) { fetchedForOpen.current = false; return }
    if (fetchedForOpen.current) return
    fetchedForOpen.current = true
    read()
    return () => { request.current += 1 }
  }, [open])
  return { ...state, refresh: read }
}

