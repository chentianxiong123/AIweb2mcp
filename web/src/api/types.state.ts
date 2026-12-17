/** 登录态（cookie / 保险箱） 相关类型（对应后端 api/state.py 的响应结构）。 */

export interface PlatformCookieInfo {
  platform: string
  name: string
  host: string
  count: number
  cookies: { name: string; domain: string; path: string; expires: number | null; value_len: number }[]
}
