<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
            <button
              class="link"
              type="button"
              :data-testid="`detail-${row.id}`"
              @click="openDetail(row)"
            >
              详情
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <!-- 详情：维修单展示接单资格凭据与核验经过，培训记录展示资质有效期 -->
    <div v-if="detailRow" class="modal-backdrop" data-testid="detail-modal">
      <div class="modal detail-modal">
        <header class="detail-head">
          <h3>
            {{ meta.entity }} #{{ detailRow.id }}
            <span v-if="isRepairOrder" class="qual-badge" :data-status="String(detailRow['接单资格状态'] || '未核验')">
              {{ detailRow['接单资格状态'] || '未核验' }}
            </span>
            <span v-if="isTraining" class="qual-badge" :data-status="String(detailRow.status)">
              资质{{ detailRow.status }}
            </span>
          </h3>
          <button class="btn ghost" type="button" data-testid="close-detail" @click="closeDetail">关闭</button>
        </header>

        <p v-if="isRepairOrder && detailRow['资格失效原因']" class="error-text" data-testid="qual-reason">
          资格失效原因：{{ detailRow['资格失效原因'] }}
        </p>

        <dl class="detail-grid">
          <template v-for="field in meta.fields" :key="field">
            <dt>{{ field }}</dt>
            <dd>{{ detailRow[field] ?? '—' }}</dd>
          </template>
          <template v-if="isRepairOrder">
            <dt>所需工种</dt>
            <dd data-testid="detail-required-trade">{{ detailRow['所需工种'] || '—' }}</dd>
          </template>
          <template v-if="isTraining">
            <dt>实际有效期至</dt>
            <dd data-testid="detail-expiry">{{ detailRow['有效期至'] || '—' }}</dd>
          </template>
          <dt>当前状态</dt>
          <dd>{{ detailRow.status }}</dd>
        </dl>

        <section v-if="isRepairOrder && currentCheck" class="detail-section" data-testid="current-check">
          <h4>当前人员资格核对</h4>
          <p :class="currentCheck.ok ? 'ok-text' : 'error-text'">
            {{ currentCheck.person || '未指定' }}：
            {{ currentCheck.ok ? '具备所需工种资格' : '不具备所需工种资格' }}
          </p>
          <p class="detail-note">{{ currentCheck.message }}</p>
        </section>

        <section v-if="isRepairOrder" class="detail-section">
          <h4>接单资格凭据</h4>
          <table v-if="credentials.length" class="data-table compact">
            <thead>
              <tr>
                <th>凭据编号</th><th>维修人员</th><th>资质工种</th><th>考核成绩</th>
                <th>有效期至</th><th>核验方式</th><th>状态</th><th>失效原因</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="item in credentials" :key="String(item['凭据编号'])" :data-testid="`credential-${item['凭据编号']}`">
                <td>{{ item['凭据编号'] }}</td>
                <td>{{ item['维修人员'] }}</td>
                <td>{{ item['资质工种'] }}</td>
                <td>{{ item['考核成绩'] }}</td>
                <td>{{ item['有效期至'] }}</td>
                <td>{{ item['核验方式'] }}</td>
                <td>{{ item['状态'] }}</td>
                <td>{{ item['失效原因'] || '—' }}</td>
              </tr>
            </tbody>
          </table>
          <p v-else class="detail-note">尚无接单资格凭据，接单时会核验工种并生成凭据。</p>
        </section>

        <section v-if="isRepairOrder" class="detail-section">
          <h4>人员权限核验经过</h4>
          <ul v-if="verificationLogs.length" class="detail-log">
            <li v-for="(item, index) in verificationLogs" :key="index">
              <span class="log-time">{{ item['时间'] }}</span>
              {{ item['动作'] }}
              <strong>{{ item['人员'] }}</strong>
              <span :class="item['结果'] === '通过' ? 'ok-text' : 'error-text'">{{ item['结果'] }}</span>
              <span class="detail-note">{{ item['说明'] }}</span>
            </li>
          </ul>
          <p v-else class="detail-note">暂无核验记录。</p>
        </section>

        <section v-if="isRepairOrder" class="detail-section">
          <h4>交接 / 改派记录</h4>
          <ul v-if="handoverLogs.length" class="detail-log">
            <li v-for="(item, index) in handoverLogs" :key="index">
              <span class="log-time">{{ item['时间'] }}</span>
              {{ item['类型'] }}：{{ item['原维修人员'] }} → {{ item['接收人员'] }}
              <span class="detail-note">
                原凭据 {{ item['原凭据'] || '无' }}，新凭据 {{ item['新凭据'] }}
                （原资质 #{{ item['原资质编号'] ?? '无' }}，新资质 #{{ item['新资质编号'] }}）
              </span>
            </li>
          </ul>
          <p v-else class="detail-note">暂无交接或改派记录。</p>
        </section>

        <div v-if="detailActions.length" class="detail-actions">
          <button
            v-for="action in detailActions"
            :key="action"
            class="btn"
            type="button"
            :data-testid="`detail-action-${action}`"
            @click="runDetailAction(action)"
          >
            {{ action }}
          </button>
        </div>
        <p v-if="detailError" class="error-text" data-testid="detail-error">{{ detailError }}</p>
      </div>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <label v-for="field in meta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <!-- 跨模块数据流联动展示 -->
    <details v-if="dataFlows.length" class="data-flow-panel">
      <summary>
        跨模块数据流联动
        <span class="flow-badge">{{ dataFlows.length }}条</span>
      </summary>
      <ul class="flow-list">
        <li v-for="flow in dataFlows" :key="flow.key" class="flow-item">
          <span class="flow-direction">
            {{ flow.sourceLabel }} &#10132; {{ flow.targetLabel }}
          </span>
          <span class="flow-desc">{{ flow.desc }}</span>
        </li>
      </ul>
    </details>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  getEntry,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { MODULES } from '@/data/modules'
import type { EntryRow } from '@/data/types'

// 跨模块数据流定义
const DATA_FLOW_DEFS: Record<string, { key: string, name: string, desc: string, source: string, target: string }> = {
  'check_result_to_fault_report': { key: 'check_result_to_fault_report', name: '巡检记录→故障上报', desc: '审核通过且异常时自动创建故障上报草稿', source: 'check_result', target: 'fault_report' },
  'fault_to_repair_order': { key: 'fault_to_repair_order', name: '故障上报→维修派单', desc: '确认故障后自动生成维修派单草稿', source: 'fault_report', target: 'repair_order' },
  'repair_to_spare_part': { key: 'repair_to_spare_part', name: '维修派单→配件管理', desc: '完工时自动扣减配件数量', source: 'repair_order', target: 'spare_part' },
  'meter_to_energy_alarm': { key: 'meter_to_energy_alarm', name: '仪表抄录→能耗分析', desc: '异常标记自动联动能耗分析报警', source: 'meter_reading', target: 'energy_usage' },
  'safety_to_maintain_task': { key: 'safety_to_maintain_task', name: '安全检查→保养记录', desc: '隐患确认后自动创建整修保养任务', source: 'safety_check', target: 'maintain_record' },
  'calibration_to_maintain_status': { key: 'calibration_to_maintain_status', name: '设备校准→保养记录', desc: '校准过期时自动更新保养状态', source: 'calibration', target: 'maintain_record' },
  'check_result_to_patrol_task': { key: 'check_result_to_patrol_task', name: '巡检记录→巡检任务', desc: '审核通过后更新关联任务为已完成', source: 'check_result', target: 'patrol_task' },
  'repair_to_fault_fixed': { key: 'repair_to_fault_fixed', name: '维修派单→故障上报', desc: '完工后标记关联故障为已修复', source: 'repair_order', target: 'fault_report' },
}

const MODULE_NAME_MAP: Record<string, string> = Object.fromEntries(
  MODULES.map((m) => [m.key, m.name])
)

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = meta.fields.slice(0, 3)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)
const dataFlows = computed(() =>
  Object.values(DATA_FLOW_DEFS)
    .filter((f) => f.source === meta.key || f.target === meta.key)
    .map((f) => ({
      ...f,
      sourceLabel: MODULE_NAME_MAP[f.source] || f.source,
      targetLabel: MODULE_NAME_MAP[f.target] || f.target,
    })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(meta.key, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function performAction(action: string, row: EntryRow): Promise<string> {
  let person: string | undefined
  let remark: string | undefined
  // 这些动作需要指定人员，弹窗里由用户输入，便于交接/改派到具体持证人员。
  if (NEEDS_PERSON_ACTIONS.includes(action)) {
    const input = window.prompt(`请输入${action}的维修人员姓名`, String(row['维修人员'] || ''))
    if (input === null) return ''
    person = input.trim()
    if (!person) throw new Error(`${action}需要指定维修人员`)
    remark = window.prompt(`${action}说明（可留空）`, '') ?? undefined
  }
  const result = await applyAction(meta.key, Number(row.id), action, { person, remark })
  if (!result.ok) throw new Error(result.message)
  await reload()
  if (detailRow.value && Number(detailRow.value.id) === Number(row.id)) {
    await refreshDetail(Number(row.id))
  }
  return result.message
}

async function runAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  try {
    await performAction(action, row)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

const NEEDS_PERSON_ACTIONS = ['安排交接', '改派人员']

const isRepairOrder = meta.key === 'repair_order'
const isTraining = meta.key === 'training'

const detailRow = ref<EntryRow | null>(null)
const detailError = ref('')
const credentials = computed<Record<string, string | number>[]>(() =>
  ((detailRow.value?.['接单资格凭据'] as Record<string, string | number>[] | undefined) ?? []),
)
const verificationLogs = computed<Record<string, string | number>[]>(() =>
  ((detailRow.value?.['接单核验记录'] as Record<string, string | number>[] | undefined) ?? []),
)
const handoverLogs = computed<Record<string, string | number>[]>(() =>
  ((detailRow.value?.['交接记录'] as Record<string, string | number>[] | undefined) ?? []),
)
const currentCheck = computed<Record<string, unknown> | null>(() =>
  (detailRow.value?.['当前人员资格'] as Record<string, unknown> | undefined) ?? null,
)
const detailActions = computed<string[]>(() => {
  const row = detailRow.value
  if (!row) return []
  if (meta.key === 'training') {
    return row.status === '已签认' || row.status === '已归档' ? ['撤销资格'] : []
  }
  if (meta.key !== 'repair_order') return []
  // 失去资格时只提供交接 / 改派，明确从原维修单继续处理。
  if (row['接单资格状态'] === '资格失效') return ['安排交接', '改派人员']
  if (row.status === '待接单') return ['接单维修', '核验资质', '改派人员']
  if (row.status === '维修中') return ['开始作业', '核验资质', '安排交接', '改派人员', '完工汇报']
  return []
})

async function refreshDetail(id: number) {
  try {
    detailRow.value = await getEntry(meta.key, id)
  } catch (error) {
    detailError.value = error instanceof Error ? error.message : '详情读取失败'
  }
}

async function openDetail(row: EntryRow) {
  detailError.value = ''
  detailRow.value = row
  await refreshDetail(Number(row.id))
}

function closeDetail() {
  detailRow.value = null
  detailError.value = ''
}

async function runDetailAction(action: string) {
  const row = detailRow.value
  if (!row) return
  detailError.value = ''
  try {
    await performAction(action, row)
  } catch (error) {
    detailError.value = error instanceof Error ? error.message : '操作失败'
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
