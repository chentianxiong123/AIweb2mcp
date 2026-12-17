/**
 * API 类型与客户端入口（**已按域拆分** → `src/api/*`，本文件只做 re-export）。
 *
 * - `src/api/client.ts`：HTTP 底座（鉴权头 / JSON / 错误）
 * - `src/api/types.<域>.ts`：类型（platforms/system/sessions/archive/tasks/state）
 * - `src/api/<域>.ts`：各域接口
 * - `src/api/index.ts`：聚合出 `api` 对象
 *
 * 组件保持 `import { api } from '../lib/api'` 不变（薄壳，路径稳定）。
 */
export * from '../api'
