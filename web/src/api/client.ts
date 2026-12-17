/** HTTP 客户端：统一鉴权头 + JSON 包装 + 错误处理（各域模块共用）。 */

/** 访问密码存 localStorage；每次请求带 Bearer */
export const getPassword = () => localStorage.getItem('aiweb2mcp_password') || ''
export const setPasswordLocal = (v: string) => {
  if (v) localStorage.setItem('aiweb2mcp_password', v)
  else localStorage.removeItem('aiweb2mcp_password')
}

function authHeaders(): Record<string, string> {
  const p = getPassword()
  return p ? { Authorization: `Bearer ${p}` } : {}
}

export async function j<T>(url: string, opt?: RequestInit): Promise<T> {
  const r = await fetch(url, {
    ...opt,
    headers: { ...authHeaders(), ...(opt?.headers || {}) },
  })
  if (r.status === 401 && getPassword()) {
    setPasswordLocal('')  // 密码错了，清掉让重新输入
  }
  if (!r.ok) {
    let detail = `HTTP ${r.status}`
    try {
      const body = await r.json()
      detail = body?.detail || body?.message || detail
    } catch {
      /* 非 JSON 响应：用状态码兜底 */
    }
    throw new Error(detail)
  }
  return r.json() as Promise<T>
}

/** JSON 请求体（POST/PUT 通用） */
export const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'Content-Type': 'application/json', ...authHeaders() },
  body: JSON.stringify(body),
})
