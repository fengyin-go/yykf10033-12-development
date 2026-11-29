<template>
  <section class="evidence-section" data-testid="audit-evidence-panel">
    <header class="evidence-head">
      <div>
        <h3>审计取证授权</h3>
        <p class="evidence-desc">
          先按案签发「合同明细 / 脱敏取证」授权，稽核员才能带着有效证明领取抽查；撤回授权不会改写已签入的签认记录。
        </p>
      </div>
      <span v-if="message" class="evidence-msg" :class="{ error: isError }">{{ message }}</span>
    </header>

    <div class="evidence-grid">
      <label class="evidence-field">
        <span>审计单</span>
        <select v-model.number="auditId" data-testid="evidence-audit" @change="refreshAll">
          <option v-for="row in audits" :key="row.id" :value="Number(row.id)">
            #{{ row.id }} {{ row['审计范围'] }}
          </option>
        </select>
      </label>
      <label class="evidence-field">
        <span>关联合同</span>
        <select v-model.number="contractId" data-testid="evidence-contract">
          <option v-for="row in contracts" :key="row.id" :value="Number(row.id)">
            #{{ row.id }} {{ row['合同编号'] }}（{{ row['关联申请'] }}）
          </option>
        </select>
      </label>
      <label class="evidence-field">
        <span>授权范围</span>
        <select v-model="scope" data-testid="evidence-scope">
          <option value="合同明细">合同明细</option>
          <option value="脱敏取证">脱敏取证</option>
        </select>
      </label>
      <label class="evidence-field">
        <span>抽查要求范围</span>
        <select v-model="requiredScope" data-testid="evidence-required-scope">
          <option value="">按审计单抽查范围</option>
          <option value="合同明细">合同明细</option>
          <option value="脱敏取证">脱敏取证</option>
        </select>
      </label>
      <div class="evidence-actions">
        <button class="btn primary" data-testid="evidence-issue" type="button" @click="issue">
          签发授权
        </button>
        <button class="btn" data-testid="evidence-claim" type="button" @click="claim">
          领取抽查
        </button>
        <button class="btn" data-testid="evidence-verify-permission" type="button" @click="verifyPermission">
          核验取证权限
        </button>
      </div>
    </div>

    <p v-if="permissionText" class="evidence-permission" data-testid="evidence-permission-result">
      {{ permissionText }}
    </p>

    <h4 class="evidence-subhead">授权记录</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>授权编号</th><th>案件编号</th><th>授权范围</th><th>版本</th><th>状态</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="auth in authorizations" :key="String(auth.id)" :data-testid="`auth-row-${auth.id}`">
          <td>{{ auth['授权编号'] }}</td>
          <td>{{ auth['案件编号'] }}</td>
          <td>{{ auth['授权范围'] }}</td>
          <td>v{{ auth['版本'] }}</td>
          <td>{{ auth.status }}</td>
          <td>
            <button
              class="link"
              type="button"
              :disabled="auth.status !== '有效'"
              :data-testid="`auth-revoke-${auth.id}`"
              @click="revoke(auth)"
            >
              撤回授权
            </button>
          </td>
        </tr>
        <tr v-if="!authorizations.length">
          <td colspan="6" class="empty-state">该审计单下还没有取证授权</td>
        </tr>
      </tbody>
    </table>

    <h4 class="evidence-subhead">本轮可用凭据（授权范围 / 实际签出版本）</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>凭据编号</th><th>案件编号</th><th>授权范围</th><th>实际签出版本</th><th>状态</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="cred in credentials" :key="String(cred.id)" :data-testid="`cred-row-${cred.id}`">
          <td>{{ cred['凭据编号'] }}</td>
          <td>{{ cred['案件编号'] }}</td>
          <td>{{ cred['授权范围'] }}</td>
          <td>v{{ cred['实际签出版本'] }}</td>
          <td>{{ cred.status }}</td>
          <td class="row-actions">
            <button
              v-if="cred.status === '待签'"
              class="link"
              type="button"
              :data-testid="`cred-checkin-${cred.id}`"
              @click="signIn(cred)"
            >
              签入
            </button>
            <button
              v-if="cred.status === '待签'"
              class="link"
              type="button"
              :data-testid="`cred-terminate-${cred.id}`"
              @click="terminate(cred)"
            >
              按范围终止
            </button>
          </td>
        </tr>
        <tr v-if="!credentials.length">
          <td colspan="6" class="empty-state">本轮还没有可用凭据</td>
        </tr>
      </tbody>
    </table>

    <h4 class="evidence-subhead">抽查可签性</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>抽查编号</th><th>案件编号</th><th>可签</th><th>可计入本轮</th><th>需补领授权</th><th>下一步</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="item in eligibility" :key="String(item.sample_id)" :data-testid="`elig-row-${item.sample_id}`">
          <td>{{ item['抽查编号'] }}</td>
          <td>{{ item['案件编号'] }}</td>
          <td>{{ item['可签'] ? '是' : '否' }}</td>
          <td>{{ item['可计入本轮'] ? '是' : '否' }}</td>
          <td>{{ item['需补领授权'] ? '是' : '否' }}</td>
          <td>{{ item['下一步'] }}</td>
        </tr>
        <tr v-if="!eligibility.length">
          <td colspan="6" class="empty-state">还没有领取抽查</td>
        </tr>
      </tbody>
    </table>

    <h4 class="evidence-subhead">回写待办（核对抽查与凭据案件）</h4>
    <table class="data-table">
      <thead>
        <tr>
          <th>待办编号</th><th>抽查案件</th><th>凭据案件</th><th>案件一致</th><th>授权范围</th><th>签出版本</th><th>状态</th><th>操作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="todo in todos" :key="String(todo.id)" :data-testid="`todo-row-${todo.id}`">
          <td>{{ todo['待办编号'] }}</td>
          <td>{{ todo['抽查案件'] }}</td>
          <td>{{ todo['凭据案件'] }}</td>
          <td>{{ todo['案件一致'] ? '一致' : '不一致' }}</td>
          <td>{{ todo['授权范围'] }}</td>
          <td>v{{ todo['实际签出版本'] }}</td>
          <td>{{ todo.status }}</td>
          <td>
            <button
              v-if="todo.status === '待核对'"
              class="link"
              type="button"
              :data-testid="`todo-verify-${todo.id}`"
              @click="verify(todo)"
            >
              核对案件
            </button>
          </td>
        </tr>
        <tr v-if="!todos.length">
          <td colspan="8" class="empty-state">还没有回写的取证结果</td>
        </tr>
      </tbody>
    </table>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import { listEntries } from '@/api/backend-service'
import {
  claimSample,
  checkout,
  checkin,
  issueAuthorization,
  listAuthorizations,
  listRoundCredentials,
  listSamples,
  listTodos,
  revokeAuthorization,
  sampleEligibility,
  terminateCredential,
  verifyPermission as verifyPermissionApi,
  verifyTodo,
} from '@/api/audit-evidence'
import type { EntryRow } from '@/data/types'

const props = defineProps<{ rows: EntryRow[] }>()

const audits = computed(() => props.rows)
const contracts = ref<EntryRow[]>([])
const auditId = ref<number>(props.rows[0] ? Number(props.rows[0].id) : 1)
const contractId = ref<number>(0)
const scope = ref('合同明细')
const requiredScope = ref('')
const authorizations = ref<Array<Record<string, unknown>>>([])
const credentials = ref<Array<Record<string, unknown>>>([])
const samples = ref<Array<Record<string, unknown>>>([])
const eligibility = ref<Array<Record<string, unknown>>>([])
const todos = ref<Array<Record<string, unknown>>>([])
const message = ref('')
const isError = ref(false)
const permissionText = ref('')

function notify(text: string, error = false) {
  message.value = text
  isError.value = error
}

async function loadContracts() {
  try {
    const payload = await listEntries('contract', {})
    contracts.value = payload.items
    if (!contractId.value && contracts.value.length) {
      contractId.value = Number(contracts.value[0].id)
    }
  } catch {
    contracts.value = []
  }
}

async function refreshAll() {
  if (!auditId.value) return
  try {
    const [auths, creds, samplePage, todoPage] = await Promise.all([
      listAuthorizations(auditId.value),
      listRoundCredentials(auditId.value),
      listSamples(auditId.value),
      listTodos(auditId.value),
    ])
    authorizations.value = auths.items
    credentials.value = creds.items
    samples.value = samplePage.items
    todos.value = todoPage.items
    const rows: Array<Record<string, unknown>> = []
    for (const sample of samples.value) {
      rows.push(await sampleEligibility(Number(sample.id)))
    }
    eligibility.value = rows
  } catch (error) {
    notify(error instanceof Error ? error.message : '取证数据读取失败', true)
  }
}

async function issue() {
  try {
    const result = await issueAuthorization({
      audit_id: auditId.value,
      contract_id: contractId.value,
      scope: scope.value,
    })
    notify(result.message, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '签发失败', true)
  }
}

async function claim() {
  try {
    const result = await claimSample({
      audit_id: auditId.value,
      contract_id: contractId.value,
      ...(requiredScope.value ? { required_scope: requiredScope.value } : {}),
    })
    notify(result.message, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '领取失败', true)
  }
}

async function verifyPermission() {
  try {
    const result = await verifyPermissionApi({
      audit_id: auditId.value,
      contract_id: contractId.value,
      scope: requiredScope.value || '合同明细',
    })
    permissionText.value = result.message
  } catch (error) {
    permissionText.value = error instanceof Error ? error.message : '核验失败'
  }
}

async function revoke(auth: Record<string, unknown>) {
  try {
    const result = await revokeAuthorization(Number(auth.id), { actor: '审批主管' })
    const conflicts = (result.entry as { conflicts?: Array<Record<string, unknown>> } | null)?.conflicts ?? []
    const tip = conflicts.length
      ? `；冲突待签凭据 ${conflicts.map((c) => c['凭据编号']).join('、')}，可按取证范围终止或依独立授权签入`
      : ''
    notify(result.message + tip, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '撤回失败', true)
  }
}

async function signIn(cred: Record<string, unknown>) {
  try {
    const result = await checkin(Number(cred.id))
    notify(result.message, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '签入失败', true)
  }
}

async function terminate(cred: Record<string, unknown>) {
  try {
    const result = await terminateCredential(Number(cred.id), { actor: '负责人' })
    notify(result.message, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '终止失败', true)
  }
}

async function verify(todo: Record<string, unknown>) {
  try {
    const result = await verifyTodo(Number(todo.id))
    notify(result.message, !result.ok)
    await refreshAll()
  } catch (error) {
    notify(error instanceof Error ? error.message : '核对失败', true)
  }
}

watch(() => props.rows, (rows) => {
  if (rows.length && !rows.some((row) => Number(row.id) === auditId.value)) {
    auditId.value = Number(rows[0].id)
  }
  void refreshAll()
})

onMounted(async () => {
  await loadContracts()
  await refreshAll()
})

// 供合同页在领取后刷新
defineExpose({ refreshAll, checkout })
</script>

<style scoped>
.evidence-section { margin-top: 20px; background: #fff; border: 1px solid var(--border); border-radius: 8px; padding: 14px 16px; }
.evidence-head { display: flex; justify-content: space-between; gap: 12px; align-items: flex-start; }
.evidence-desc { color: var(--muted); font-size: 12px; margin: 4px 0 10px; }
.evidence-msg { font-size: 12px; color: #047857; }
.evidence-msg.error { color: #b42318; }
.evidence-grid { display: flex; flex-wrap: wrap; gap: 10px; align-items: flex-end; margin-bottom: 10px; }
.evidence-field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--muted); }
.evidence-field select { padding: 6px 10px; border: 1px solid var(--border); border-radius: 6px; min-width: 180px; }
.evidence-actions { display: flex; gap: 8px; }
.evidence-permission { font-size: 12px; color: #1d4ed8; margin: 4px 0 12px; }
.evidence-subhead { margin: 16px 0 8px; font-size: 13px; }
</style>
