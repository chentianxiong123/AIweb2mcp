import { t } from '@/lib/i18n'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'

interface Props {
  /** 可选客户端名 */
  clients: string[]
  /** 可选模型名 */
  models: string[]
  /** 可选消费者 */
  consumers: string[]
  client: string
  model: string
  consumer: string
  minDuration: string
  onClient: (v: string) => void
  onModel: (v: string) => void
  onConsumer: (v: string) => void
  onMinDuration: (v: string) => void
}

/** 任务日志的高级筛选条（客户端 / 模型 / 消费者 / 最短耗时）。 */
export default function AdvancedFilters(p: Props) {
  return (
    <div className="mb-3 flex flex-wrap items-center gap-2 rounded-md border p-2">
      <Select className="h-8 px-2 text-xs" value={p.client} onChange={(e) => p.onClient(e.target.value)}>
        <option value="">{t('tasks.allClients')}</option>
        {p.clients.map((c) => <option key={c} value={c}>{c}</option>)}
      </Select>
      <Select className="h-8 px-2 text-xs" value={p.model} onChange={(e) => p.onModel(e.target.value)}>
        <option value="">{t('tasks.allModels')}</option>
        {p.models.map((m) => <option key={m} value={m}>{m}</option>)}
      </Select>
      <Select className="h-8 px-2 text-xs" value={p.consumer} onChange={(e) => p.onConsumer(e.target.value)}>
        <option value="">{t('tasks.allConsumers')}</option>
        {p.consumers.map((c) => <option key={c} value={c}>{c}</option>)}
      </Select>
      <label className="flex items-center gap-1 text-xs text-muted-foreground">
        {t('tasks.minDuration')}
        <Input type="number" min={0} step={0.1} className="h-8 w-24 px-2 text-xs"
          value={p.minDuration} onChange={(e) => p.onMinDuration(e.target.value)} placeholder="0" />
      </label>
    </div>
  )
}
