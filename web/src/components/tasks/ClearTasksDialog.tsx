import { t } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Dialog, DialogContent, DialogHeader, DialogTitle } from '@/components/ui/dialog'

export type ClearMode = 'all' | 'filtered' | 'before'

interface Props {
  open: boolean
  onOpenChange: (v: boolean) => void
  mode: ClearMode
  onMode: (v: ClearMode) => void
  beforeDate: string
  onBeforeDate: (v: string) => void
  confirm: string
  onConfirm: (v: string) => void
  /** 命中预览（null = 还没预览） */
  preview: { matched: number; total: number } | null
  err: string
  busy: boolean
  /** 当前筛选命中的总数（filtered 模式展示） */
  filteredTotal: number | null
  onPreview: () => void
  onClear: () => void
}

/** 任务清理确认框：filtered（当前筛选）/ before（某日期前）/ all（全量，需输入 CLEAR）。 */
export default function ClearTasksDialog(p: Props) {
  return (
    <Dialog open={p.open} onOpenChange={p.onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle>{t('tasks.clearTitle')}</DialogTitle>
        </DialogHeader>
        <div className="space-y-3 text-sm">
          <label className="flex cursor-pointer items-center gap-2">
            <input type="radio" name="clearMode" checked={p.mode === 'filtered'}
              onChange={() => p.onMode('filtered')} />
            {t('tasks.clearFiltered')}
            {p.mode === 'filtered' && p.filteredTotal !== null &&
              <span className="text-muted-foreground">({t('tasks.filtered')}: {p.filteredTotal})</span>}
          </label>
          <label className="flex cursor-pointer flex-wrap items-center gap-2">
            <input type="radio" name="clearMode" checked={p.mode === 'before'}
              onChange={() => p.onMode('before')} />
            {t('tasks.clearBefore')}
            <Input type="date" className="h-8 w-[150px] px-2 text-xs" value={p.beforeDate}
              onChange={(e) => p.onBeforeDate(e.target.value)} />
          </label>
          <label className="flex cursor-pointer items-center gap-2 text-destructive">
            <input type="radio" name="clearMode" checked={p.mode === 'all'}
              onChange={() => p.onMode('all')} />
            {t('tasks.clearAll')}
          </label>
          {p.mode === 'all' && (
            <Input className="h-8 px-2 text-xs" placeholder={t('tasks.clearConfirmAll')}
              value={p.confirm} onChange={(e) => p.onConfirm(e.target.value)} />
          )}
          {p.preview && (
            <p className="text-xs text-muted-foreground">
              {t('tasks.clearPreview').replace('{n}', String(p.preview.matched)).replace('{total}', String(p.preview.total))}
            </p>
          )}
          {p.err && <p className="text-xs text-destructive">{p.err}</p>}
        </div>
        <div className="flex justify-end gap-2">
          <Button variant="outline" size="sm" onClick={() => p.onOpenChange(false)}>{t('plat.cancel')}</Button>
          <Button variant="outline" size="sm" onClick={p.onPreview}>{t('tasks.clear')}</Button>
          <Button variant="destructive" size="sm"
            disabled={p.busy || !p.preview || p.preview.matched === 0 || (p.mode === 'all' && p.confirm !== 'CLEAR')}
            onClick={p.onClear}>
            {t('tasks.clear')}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  )
}
