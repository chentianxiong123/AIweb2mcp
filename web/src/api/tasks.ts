/** 任务域 API：日志分页查询、导出、清理（预览 + 执行）。 */
import { j, json } from './client'
import type { TaskLog, TaskPage, TaskQuery, TaskClearReq } from './types.tasks'

/** 查询参数 → URLSearchParams（tasks / tasksExport 共用） */
function queryParams(query: TaskQuery): URLSearchParams {
  const p = new URLSearchParams()
  if (query.status) p.set('status', query.status)
  if (query.platform) p.set('platform', query.platform)
  if (query.q?.trim()) p.set('q', query.q.trim())
  if (query.since) p.set('since', String(query.since))
  if (query.until) p.set('until', String(query.until))
  if (query.clientName) p.set('client_name', query.clientName)
  if (query.consumer) p.set('consumer', query.consumer)
  if (query.model) p.set('model', query.model)
  if (query.minDurationMs) p.set('min_duration_ms', String(query.minDurationMs))
  return p
}

export const tasksApi = {
  tasks: (query: TaskQuery = {}) => {
    const p = queryParams(query)
    p.set('page', String(query.page ?? 1))
    p.set('page_size', String(query.pageSize ?? 50))
    if (query.sort) p.set('sort', query.sort)
    if (query.order) p.set('order', query.order)
    return j<TaskPage>(`/api/tasks?${p.toString()}`)
  },
  tasksExport: async (query: TaskQuery = {}) => {
    const rows = await j<TaskLog[]>(`/api/tasks/export?${queryParams(query).toString()}`)
    const blob = new Blob([JSON.stringify(rows, null, 2)], { type: 'application/json' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = `tasks-${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.json`
    a.click()
    URL.revokeObjectURL(url)
  },
  tasksClearPreview: (req: TaskClearReq) => j<{ matched: number; total: number }>('/api/tasks/clear-preview', json({
    mode: req.mode, before: req.before ?? 0, confirm: req.confirm ?? '',
    status: req.status ?? '', platform: req.platform ?? '', q: req.q ?? '',
    since: req.since ?? 0, until: req.until ?? 0, client_name: req.clientName ?? '',
    consumer: req.consumer ?? '', model: req.model ?? '', min_duration_ms: req.minDurationMs ?? 0,
  })),
  tasksClear: (req: TaskClearReq) => j<{ deleted: number; remaining: number }>('/api/tasks/clear', json({
    mode: req.mode, before: req.before ?? 0, confirm: req.confirm ?? '',
    status: req.status ?? '', platform: req.platform ?? '', q: req.q ?? '',
    since: req.since ?? 0, until: req.until ?? 0, client_name: req.clientName ?? '',
    consumer: req.consumer ?? '', model: req.model ?? '', min_duration_ms: req.minDurationMs ?? 0,
  })),
}
