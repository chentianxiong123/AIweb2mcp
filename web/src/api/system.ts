/** 系统域 API：设置、浏览器、调度/闸门运行态。 */
import { j, json } from './client'
import type { Settings, BrowserInfo, BrowserStatus, SchedulerStatus, GateStatus } from './types.system'

export const systemApi = {
  browser: () => j<BrowserInfo>('/api/browser'),
  setBrowser: (value: string) => j<BrowserInfo>('/api/browser', json({ value })),
  settings: () => j<Settings>('/api/settings'),
  setSettings: (s: Partial<Settings>) => j<Settings>('/api/settings', json(s)),
  login: (password: string) => j<{ ok: boolean }>('/api/login', json({ password })),

  schedulerStatus: () => j<SchedulerStatus>('/api/scheduler/status'),
  gateStatus: () => j<GateStatus>('/api/gate/status'),
  browserStatus: () => j<BrowserStatus>('/api/browser/status'),
  browserStop: () => j<{ ok: boolean; running: boolean }>('/api/browser/stop', { method: 'POST' }),
}
