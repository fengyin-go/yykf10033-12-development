/** 内审取证授权接口封装：与后端 /api/audit 对齐。 */
import { request } from './client'

async function postJson<T>(path: string, body: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(body),
  })
  const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>
  if (!response.ok) {
    const detail = typeof payload.detail === 'string' ? payload.detail : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return payload as T
}

async function getJson<T>(path: string): Promise<T> {
  const response = await request(path)
  const payload = (await response.json().catch(() => ({}))) as Record<string, unknown>
  if (!response.ok) {
    const detail = typeof payload.detail === 'string' ? payload.detail : `接口返回 ${response.status}`
    throw new Error(detail)
  }
  return payload as T
}

export type ActionResult<T = Record<string, unknown>> = {
  ok: boolean
  message: string
  entry: T | null
}

export function issueAuthorization(values: {
  audit_id: number
  contract_id: number
  scope: string
  issuer?: string
  valid_until?: string | null
  note?: string
}) {
  return postJson<ActionResult>('/api/audit/authorizations', values)
}

export function revokeAuthorization(
  authId: number,
  values: { actor?: string; reason?: string },
) {
  return postJson<ActionResult>('/api/audit/authorizations/' + authId + '/revoke', values)
}

export function verifyPermission(values: {
  audit_id: number
  contract_id: number
  scope: string
}) {
  return postJson<{ allowed: boolean; message: string; authorization: Record<string, unknown> | null }>(
    '/api/audit/verify-permission',
    values,
  )
}

export function openContractDetail(values: {
  contract_id: number
  audit_id: number
  requester?: string
  purpose?: string
}) {
  return postJson<ActionResult>('/api/audit/contracts/' + values.contract_id + '/detail', {
    audit_id: values.audit_id,
    requester: values.requester,
    purpose: values.purpose,
  })
}

export function claimSample(values: {
  audit_id: number
  contract_id: number
  auditor?: string
  round_no?: string
  required_scope?: string
}) {
  return postJson<ActionResult>('/api/audit/samples', values)
}

export function listSamples(auditId?: number, auditor?: string) {
  const query = new URLSearchParams()
  if (auditId) query.set('audit_id', String(auditId))
  if (auditor) query.set('auditor', auditor)
  return getJson<{ items: Array<Record<string, unknown>>; total: number }>(
    '/api/audit/samples?' + query.toString(),
  )
}

export function checkout(sampleId: number, values: { scope: string; handler?: string }) {
  return postJson<ActionResult>('/api/audit/samples/' + sampleId + '/checkout', values)
}

export function checkin(credentialId: number, values: { signer?: string; note?: string } = {}) {
  return postJson<ActionResult>('/api/audit/credentials/' + credentialId + '/checkin', values)
}

export function terminateCredential(
  credentialId: number,
  values: { actor?: string; reason?: string },
) {
  return postJson<ActionResult>('/api/audit/credentials/' + credentialId + '/terminate', values)
}

export function listRoundCredentials(auditId: number) {
  return getJson<{ items: Array<Record<string, unknown>>; total: number }>(
    '/api/audit/round-credentials?audit_id=' + auditId,
  )
}

export function sampleEligibility(sampleId: number) {
  return getJson<Record<string, unknown>>('/api/audit/samples/' + sampleId + '/eligibility')
}

export function listAuthorizations(auditId?: number) {
  const query = auditId ? '?audit_id=' + auditId : ''
  return getJson<{ items: Array<Record<string, unknown>>; total: number }>(
    '/api/audit/authorizations' + query,
  )
}

export function listTodos(auditId?: number) {
  const query = auditId ? '?audit_id=' + auditId : ''
  return getJson<{ items: Array<Record<string, unknown>>; total: number }>(
    '/api/audit/todos' + query,
  )
}

export function verifyTodo(todoId: number) {
  return postJson<ActionResult>('/api/audit/todos/' + todoId + '/verify', {})
}

export function verifyCaseLink(sampleId: number, credentialId: number) {
  return getJson<Record<string, unknown>>(
    '/api/audit/case-link?sample_id=' + sampleId + '&credential_id=' + credentialId,
  )
}
