/** 归档 相关类型（对应后端 api/archive.py 的响应结构）。 */

export interface ArchiveSource {
  ref_id?: number | null
  title?: string
  url?: string
  snippet?: string
  date?: string
  publish_date?: string
  author?: string
  article_type?: string
}

export interface ArchiveMessage {
  role: 'user' | 'assistant' | string
  content?: string
  ts?: string
  thinking?: { type?: string; text?: string; duration_ms?: number; origin_refs?: number[] }[]
  sources?: ArchiveSource[]
}

export interface ArchiveRecord {
  schema_version?: number
  platform: string
  session_id: string
  title?: string
  url?: string
  created_at?: string
  updated_at?: string
  mode?: string
  model?: string
  messages?: ArchiveMessage[]
  extraction?: {
    source?: string
    strategy?: string
    complete?: boolean
    message_count?: number
    source_count?: number
  }
}

export interface ArchiveJob {
  job_id: string
  platform: string

  limit?: number
  status: 'running' | 'done' | 'failed' | string
  stage?: string
  total: number
  done: number
  skipped: number
  failed: number
  current?: string
  error?: string
  elapsed?: number
}
