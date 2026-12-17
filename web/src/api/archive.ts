/** 归档域 API：启动归档、任务状态、记录读取、导出。 */
import { j } from './client'
import type { ArchiveJob, ArchiveRecord } from './types.archive'

export const archiveApi = {
  archivePlatforms: () => j<{ platforms: string[] }>('/api/archive/platforms'),
  archiveStart: (platform: string, limit: number) =>
    j<{ job_id: string; platform: string }>('/api/archive/start', {
      method: 'POST', body: JSON.stringify({ platform, limit }),
    }),
  archiveStatus: () => j<{ jobs: ArchiveJob[] }>('/api/archive/status'),
  archiveRecords: (platform: string, limit: number) =>
    j<ArchiveRecord[]>('/api/archive/records?platform=' + encodeURIComponent(platform) + '&limit=' + limit),
  archiveExport: (platform: string, format: string) =>
    j<string>('/api/archive/export?platform=' + encodeURIComponent(platform) + '&format=' + format),
}
