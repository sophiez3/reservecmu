export type Attr = { label: string; reports: number } | null
export interface Space {
  id: number; name: string; formal_name: string; building: string; space_type: string; max_capacity: number
  amenities: string[]; table_type: { value: string | null; source: string | null }
  attributes: { noise: Attr; brightness: Attr; temperature: Attr }
  unverified_preferences: string[]; restricted_to: string | null
  availability: { known: boolean; date: string; free_windows: string[] | null }; url: string
}
export interface Meta {
  space_types: string[]; buildings: string[]; amenities: string[]; affiliations: string[]
  availability_as_of: Record<string, string>; today: string; has_current_data: boolean; demo_mode?: boolean; counts: { spaces: number; with_availability: number }
}
export interface Filters {
  space_types?: string[]; building?: string; min_capacity?: number; amenities?: string[]; table_type?: string
  noise_max?: number; brightness_min?: number; temperature?: string; start_time?: string; end_time?: string
  affiliation?: string; limit: number
}
export interface Recommendation { space: Space; reason: string }
export interface AgentReply { summary: string; recommendations: Recommendation[]; trace?: { filters: Record<string, unknown>; matches?: number; error?: string }[] }

export class ApiError extends Error {
  status: number
  constructor(status: number, msg: string) { super(msg); this.status = status }
}
// Same origin: Vercel routes /api/* to the backend; in dev, Vite proxies /api to it (see vite.config.ts).
const BASE = import.meta.env.VITE_API_URL ?? '/api'

async function req<T>(path: string, init?: RequestInit): Promise<T> {
  let r: Response
  try { r = await fetch(BASE + path, { headers: { 'Content-Type': 'application/json' }, ...init }) }
  catch { throw new ApiError(0, 'Can’t reach the server. Is the backend running?') }
  const isJson = (r.headers.get('content-type') ?? '').includes('json')
  if (!r.ok) {
    const body = isJson ? await r.json().catch(() => null) : null
    const detail = body && typeof body.detail === 'string' ? body.detail : null
    if (r.status === 404 && (!detail || detail === 'Not Found'))
      throw new ApiError(404, `The API wasn’t found at ${BASE}${path}. The backend may not be running, or an older version is still running on port 8000. Stop every backend terminal, start the latest one, then restart both servers.`)
    if (r.status >= 500 && !detail) throw new ApiError(r.status, 'Can’t reach the backend. Is it running on port 8000?')
    throw new ApiError(r.status, detail ?? r.statusText)
  }
  if (!isJson) throw new ApiError(502, 'The server returned a web page instead of data. The dev proxy to the backend isn’t active: restart npm run dev.')
  return r.json()
}

export const getMeta = () => req<Meta>('/meta')

export function searchSpaces(f: Filters) {
  const q = new URLSearchParams()
  for (const [k, v] of Object.entries(f)) {
    if (v === undefined || v === '' || (Array.isArray(v) && !v.length)) continue
    if (Array.isArray(v)) v.forEach((x) => q.append(k, x)); else q.set(k, String(v))
  }
  return req<Space[]>('/spaces?' + q)
}

export const recommend = (query: string, affiliation?: string) =>
  req<AgentReply>('/agent/recommend', { method: 'POST', body: JSON.stringify({ query, affiliation: affiliation || null }) })

export const sendFeedback = (b: { space_id: number; noise?: number; brightness?: number; temperature?: number }) =>
  req<{ ok: boolean }>('/feedback', { method: 'POST', body: JSON.stringify(b) })
