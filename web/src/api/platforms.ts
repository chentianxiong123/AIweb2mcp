/** 平台域 API：平台清单、档位（models）、选型（options）、启停。 */
import { j, json } from './client'
import type { Platform, PlatformModels, PlatformOption } from './types.platforms'

export const platformsApi = {
  platforms: () => j<Platform[]>('/api/platforms'),
  setEnabled: (platform: string, enabled: boolean) =>
    j<{ platform: string; enabled: boolean }>('/api/enabled', json({ platform, enabled })),

  /** 某平台支持的档位（模型） */
  platformModels: (key: string) => j<PlatformModels>(`/api/platforms/${key}/models`),
  /** 保存某平台支持的档位（模型） */
  savePlatformModels: (key: string, models: { list: string[]; default: string; maintained: string[]; meta: Record<string, { desc: string; speed: string }> }) =>
    j<PlatformModels>(`/api/platforms/${key}/models`, json(models)),
  /** 重命名档位 */
  renamePlatformModel: (key: string, old: string, newName: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/rename`, json({ old, new: newName })),
  /** 删除档位 */
  dropPlatformModel: (key: string, name: string) =>
    j<PlatformModels>(`/api/platforms/${key}/models/${encodeURIComponent(name)}`, { method: 'DELETE' }),

  /** 某平台支持的选型（叠加开关） */
  platformOptions: (key: string) => j<Record<string, PlatformOption>>(`/api/platforms/${key}/options`),
  /** 保存某平台支持的选型（叠加开关） */
  savePlatformOptions: (key: string, options: { options: { name: string; type: 'toggle' | 'single'; list: string[]; default: string; maintained: string[] }[] }) =>
    j<Record<string, PlatformOption>>(`/api/platforms/${key}/options`, json(options)),
}
