/** 系统设置与运行态 相关类型（对应后端 api/system.py 的响应结构）。 */

export interface Settings {
  mode: string
  browser: string
  cdp: string
  min_interval: number
  max_interval: number
  timeout?: number
  headless?: boolean
  host?: string
  port?: number
  notify?: boolean
  notify_flags?: { notify: boolean; notify_captcha: boolean; notify_success: boolean; notify_failure: boolean }
  max_log?: number
  theme?: 'light' | 'dark' | 'system'
  language?: 'zh-CN' | 'en'
  password_set?: boolean
  password?: string
  mcp_auth?: string
  ip_whitelist?: string
  // 运行节奏（2026-12-16 补：之前只能改 JSON）
  archive_page_delay_ms?: number
  api_request_delay_ms?: number
  typing_max_len?: number
  typing_delay_min_ms?: number
  typing_delay_max_ms?: number
  // 浏览器缓存（2026-12-17：不黑盒，后台可配）
  disk_cache_size_mb?: number
  cache_dir_mode?: 'auto' | 'tmpfs' | 'disk' | 'custom'
  cache_dir_custom?: string
  cache_dir_effective?: string
}

export interface BrowserInfo {
  current: string
  available: string[]
}

export interface BrowserStatus {
  running: boolean
  mode: string
  browser: string
  headless: boolean
  pages: { key: string; url: string; closed: boolean }[]
  aux_pages: { key: string; url: string; closed: boolean }[]
}

export interface SchedulerStatus {
  cooling: Record<string, { remain: number; name: string }>
  sessions: number
}

export interface GateStatus {
  busy: 'idle' | 'chat' | 'archive' | 'inspect' | 'login'
  chat_active: number
  archive_job: string
  inspect_active: boolean
  login_active: boolean
}
