import { useCallback, useEffect, useState } from 'react'
import { api, type BrowserStatus, type GateStatus, type Platform, type Session, type SchedulerStatus } from '@/lib/api'

/**
 * 仪表盘数据（平台/会话/调度/闸门/浏览器）+ 5s 轮询。
 *
 * allSettled：任一接口失败只保留失败项，其余正常渲染
 * （旧写法 Promise.all 一挂全挂——scheduler/status 曾 500 导致整页「平台总数」显示 0）。
 */
export function useDashboardData(intervalMs = 5000) {
  const [plats, setPlats] = useState<Platform[]>([])
  const [sessions, setSessions] = useState<Session[]>([])
  const [sched, setSched] = useState<SchedulerStatus | null>(null)
  const [gate, setGate] = useState<GateStatus | null>(null)
  const [browser, setBrowser] = useState<BrowserStatus | null>(null)

  const refresh = useCallback(async () => {
    const [p, s, sc, g, br] = await Promise.allSettled([
      api.platforms(),
      api.sessions(),
      api.schedulerStatus(),
      api.gateStatus(),
      api.browserStatus(),
    ])
    if (p.status === 'fulfilled') setPlats(p.value)
    else console.error('加载平台列表失败', p.reason)
    if (s.status === 'fulfilled') setSessions(s.value)
    else console.error('加载会话池失败', s.reason)
    if (sc.status === 'fulfilled') setSched(sc.value)
    else console.error('加载调度状态失败', sc.reason)
    if (g.status === 'fulfilled') setGate(g.value)
    else console.error('加载任务闸门状态失败', g.reason)
    if (br.status === 'fulfilled') setBrowser(br.value)
    else console.error('加载浏览器状态失败', br.reason)
  }, [])

  useEffect(() => {
    refresh()
    const iv = setInterval(refresh, intervalMs)
    return () => clearInterval(iv)
  }, [refresh, intervalMs])

  return { plats, sessions, sched, gate, browser, refresh }
}
