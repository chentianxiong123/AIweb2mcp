/** 平台与档位/选型 相关类型（对应后端 api/platforms.py 的响应结构）。 */

export interface Platform {
  key: string
  name: string
  url: string
  logged_in: boolean
  enabled: boolean
}

export interface PlatformModels {
  list: string[]
  default: string
  maintained: string[]
  meta: Record<string, { desc?: string; speed?: string }>
  /** 驱动内部 CSS 选择器（UI 不改，只展示） */
  selector?: string
}

export interface PlatformOption {
  type: 'toggle' | 'single'
  list: string[]
  default: string
  maintained: string[]
  /** 驱动内部 CSS 选择器（UI 不改，只展示） */
  selector?: string
}
