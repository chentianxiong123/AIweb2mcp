/** 登录域 API：登录态检测 + 拉起人工登录。 */
import { j } from './client'

export const loginApi = {
  checkLogin: (key: string) => j<{ key: string; logged_in: boolean }>(`/api/login/check?key=${key}`, { method: 'POST' }),
  startLogin: (key: string) => j<{ ok: boolean }>(`/api/login/start?key=${key}`, { method: 'POST' }),
}
