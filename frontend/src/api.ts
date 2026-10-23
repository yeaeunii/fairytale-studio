let token = ''

export async function connect(): Promise<void> {
  const response = await fetch('/api/session', { headers: { 'X-FairyTale-Client': 'local-web' } })
  if (!response.ok) throw new Error('로컬 서버에 연결하지 못했습니다. FastAPI 실행 상태를 확인하세요.')
  token = (await response.json()).token
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  const send = () => fetch(`/api${path}`, {
    method,
    headers: { 'X-FairyTale-Client': 'local-web', 'X-FairyTale-Token': token, ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  let response = await send()
  if (response.status === 401) {
    await connect()
    response = await send()
  }
  if (response.status === 405 && path.startsWith('/fish/')) {
    throw new Error('Fish Audio 저장 경로를 실행 중인 서버가 아직 모릅니다. 달빛공방 서버를 종료하고 다시 실행한 뒤 새로고침하세요.')
  }
  const payload = await response.json()
  if (!response.ok) {
    const detail = Array.isArray(payload.detail)
      ? payload.detail.map((item: { loc?: string[]; msg: string }) => `${item.loc?.join('.')}: ${item.msg}`).join('\n')
      : payload.detail
    throw new Error(detail || '요청을 처리하지 못했습니다.')
  }
  return payload as T
}

export async function upload<T>(path: string, form: FormData): Promise<T> {
  const send = () => fetch(`/api${path}`, { method: 'POST', headers: { 'X-FairyTale-Client': 'local-web', 'X-FairyTale-Token': token }, body: form })
  let response = await send()
  if (response.status === 401) {
    await connect()
    response = await send()
  }
  const payload = await response.json().catch(() => null)
  if (!response.ok) {
    const detail = payload?.detail
    throw new Error(typeof detail === 'string' ? detail : Array.isArray(detail) ? detail.map(item => item.msg || String(item)).join(', ') : `업로드 요청 실패 (HTTP ${response.status})`)
  }
  return payload as T
}

export async function mediaUrl(id: string): Promise<string> {
  const response = await fetch(`/api/assets/${id}/file`, { headers: { 'X-FairyTale-Client': 'local-web', 'X-FairyTale-Token': token } })
  if (!response.ok) throw new Error('미디어 파일을 불러오지 못했습니다.')
  return URL.createObjectURL(await response.blob())
}
