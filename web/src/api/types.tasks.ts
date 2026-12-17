/** 任务日志 相关类型（对应后端 api/tasks.py 的响应结构）。 */

export interface TaskLog {
  task_id: string
  platform: string
  status: string
  ts: number
  duration_ms?: number
  /** 下游身份（token/名字） */
  consumer?: string
  /** 客户端自报名（握手时 agent 自报；空=未自报，前端回退显示 token） */
  client_name?: string
  /** 上游模式（握手时定死） */
  model?: string
  /** 失败证据：异常类型+消息（成功为空） */
  error?: string
  /** 失败时的页面 URL */
  url?: string
}

export interface TaskPage {
  items: TaskLog[]
  total: number
  page: number
  page_size: number
  pages: number
  stats: { total: number; error: number; done: number }
  filtered_stats: { total: number; error: number; done: number; avg_duration_ms: number; max_duration_ms: number }
  options: { platforms: string[]; statuses: string[]; models: string[]; client_names: string[]; consumers: string[] }
}

export interface TaskQuery {
  page?: number
  pageSize?: number
  status?: string
  platform?: string
  q?: string
  since?: number
  until?: number
  clientName?: string
  consumer?: string
  model?: string
  minDurationMs?: number
  sort?: 'ts' | 'duration_ms'
  order?: 'asc' | 'desc'
}

export interface TaskClearReq {
  mode: 'all' | 'filtered' | 'before'
  before?: number
  confirm?: string
  status?: string
  platform?: string
  q?: string
  since?: number
  until?: number
  clientName?: string
  consumer?: string
  model?: string
  minDurationMs?: number
}
