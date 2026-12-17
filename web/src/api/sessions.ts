/** 会话域 API：会话池清单、后台打开、删除。 */
import { j, json } from './client'
import type { Session } from './types.sessions'

export const sessionsApi = {
  sessions: () => j<Session[]>('/api/sessions'),
  /** 在浏览器里后台打开该会话（立即返回，不阻塞） */
  sessionOpen: (consumer: string) =>
    j<{ accepted: boolean; url: string }>('/api/sessions/open', json({ consumer })),
  /** 删除单个会话（按 token）；账是历史事实不删 */
  sessionDelete: (consumer: string) =>
    j<{ ok: boolean }>('/api/sessions/delete', json({ consumer })),
}
