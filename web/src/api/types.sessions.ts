/** 会话池 相关类型（对应后端 api/sessions.py 的响应结构）。 */

export interface Session {
  key: string
  /** 下游身份（token） */
  consumer: string
  /** 客户端自报名（握手时 agent 自报，如 pi；空=未自报） */
  client_name?: string
  /** 绑定的上游平台（握手时定死） */
  platform: string
  /** 绑定的模式（握手时定死；平台无模式概念时为空） */
  model: string
  /** 绑定的选型快照（握手时按控制台默认定死，如 {联网:'开'}；老会话可能缺失） */
  options?: Record<string, string>
  cid: string
  url: string
  /** 会话标题/简介（首轮提问自动生成） */
  title: string
  last_used: number
  /** 对话轮数 */
  rounds?: number
  /** 成功调用次数 */
  calls?: number
  /** 首次绑定时间（判断会话年龄，过老可能已失效） */
  created_at?: number
}
