/**
 * API 聚合入口（2026-12-16 按域拆分）。
 *
 * 结构：client（HTTP 底座）→ types.<域>（类型）→ <域>（接口）→ 本文件聚合。
 * 组件统一 `import { api } from '../lib/api'`（lib/api 只是 re-export，路径不变）。
 */
import { platformsApi } from './platforms'
import { systemApi } from './system'
import { sessionsApi } from './sessions'
import { archiveApi } from './archive'
import { tasksApi } from './tasks'
import { stateApi } from './state'
import { loginApi } from './login'

export * from './types.platforms'
export * from './types.system'
export * from './types.sessions'
export * from './types.archive'
export * from './types.tasks'
export * from './types.state'
export { getPassword, setPasswordLocal } from './client'

export const api = {
  ...platformsApi,
  ...systemApi,
  ...sessionsApi,
  ...archiveApi,
  ...tasksApi,
  ...stateApi,
  ...loginApi,
}
