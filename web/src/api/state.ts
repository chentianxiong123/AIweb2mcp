/** 登录态域 API：全量导出/导入、平台 cookie 增删、Cookie 保险箱。 */
import { j, json } from './client'
import type { PlatformCookieInfo } from './types.state'

export const stateApi = {
  exportState: () => j<{ ok: boolean; path: string }>('/api/state/export', { method: 'POST' }),
  importState: () => j<{ ok: boolean; count: number }>('/api/state/import', { method: 'POST' }),
  // 细颗粒度：per-platform 登录态
  statePlatforms: () => j<{ ok: boolean; platforms: PlatformCookieInfo[] }>('/api/state/platforms'),
  exportPlatform: (key: string) =>
    j<{ ok: boolean; path: string; count: number }>(`/api/state/export-platform?key=${key}`, { method: 'POST' }),
  importPlatform: (key: string) =>
    j<{ ok: boolean; count: number; error?: string }>(`/api/state/import-platform?key=${key}`, { method: 'POST' }),
  cookieDelete: (key: string, name: string, domain: string) =>
    j<{ ok: boolean }>('/api/state/cookie/delete', json({ key, name, domain })),
  cookieAdd: (key: string, name: string, value: string, domain: string, path = '/') =>
    j<{ ok: boolean }>('/api/state/cookie/add', json({ key, name, value, domain, path })),
  // Cookie 保险箱：单平台多账号命名快照 + 替换式切换
  vaultSave: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; count: number; path: string }>('/api/state/vault/save', { method: 'POST', ...json({ key, name }) }),
  vaultList: (key: string) =>
    j<{ ok: boolean; key: string; vaults: { name: string; count: number; mtime: number }[] }>(`/api/state/vault/list?key=${encodeURIComponent(key)}`),
  vaultSwitch: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; removed: number; loaded: number; need_reload: boolean; error?: string }>(`/api/state/vault/switch`, { method: 'POST', ...json({ key, name }) }),
  vaultDelete: (key: string, name: string) =>
    j<{ ok: boolean; key: string; name: string; error?: string }>(`/api/state/vault/delete`, { method: 'POST', ...json({ key, name }) }),
}
