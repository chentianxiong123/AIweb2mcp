import { Check, Pencil, Plus, Trash2, X } from 'lucide-react'
import { t } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'

/** 一个档位（模型）行：maintained=false = 禁用项（可见不可选，选中报 NOT_MAINTAINED） */
export interface ModelRow {
  name: string
  desc: string
  speed: string
  maintained: boolean
}

interface Props {
  /** 平台 key（radio name 用） */
  platformKey: string
  rows: ModelRow[]
  defaultModel: string
  busy: boolean
  renaming: string | null
  renameText: string
  adding: boolean
  newName: string
  setRenaming: (v: string | null) => void
  setRenameText: (v: string) => void
  setAdding: (v: boolean) => void
  setNewName: (v: string) => void
  setDefaultModel: (v: string) => void
  onRename: (old: string) => void
  onDrop: (name: string) => void
  onAdd: () => void
  /** 保存整表（默认档 / 描述改动 / 维护标记变化） */
  onSave: (rows: ModelRow[], defaultModel: string) => void
  /** 行内改描述（本地态更新） */
  onRowChange: (rows: ModelRow[]) => void
  /** 清错误提示 */
  onClearErr: () => void
  /** 设错误提示 */
  onErr: (msg: string) => void
}

export default function ModelsSection(p: Props) {
  const { rows, defaultModel, busy } = p
  return (
  <section className="space-y-2">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold">{t('plat.modelsTitle')}</h3>
          <Button variant="outline" size="sm" className="gap-1" onClick={() => p.setAdding(true)} disabled={busy}>
            <Plus className="h-3.5 w-3.5" /> {t('plat.add')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">
          {t('plat.modelsHint')}
        </p>

        {rows.length === 0 && !busy && (
          <div className="rounded-md border border-dashed py-4 text-center text-xs text-muted-foreground">
            {t('plat.noModels')}
          </div>
        )}

        <div className="space-y-1.5" role="radiogroup" aria-label={t('plat.modelsTitle')}>
          {rows.map((r) => {
            const isDefault = defaultModel === r.name
            return (
              <div key={r.name} className="flex flex-wrap items-center gap-2 rounded-lg border px-3 py-2">
                {p.renaming === r.name ? (
                  <>
                    <Input
                      className="h-7 w-40"
                      value={p.renameText}
                      autoFocus
                      onChange={(e) => p.setRenameText(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') p.onRename(r.name)
                        if (e.key === 'Escape') p.setRenaming(null)
                      }}
                    />
                    <Button size="sm" className="h-7 gap-1" onClick={() => p.onRename(r.name)} disabled={busy}>
                      <Check className="h-3.5 w-3.5" />
                    </Button>
                    <Button variant="ghost" size="sm" className="h-7" onClick={() => p.setRenaming(null)}>
                      <X className="h-3.5 w-3.5" />
                    </Button>
                  </>
                ) : (
                  <>
                    <div className="flex min-w-[180px] items-center gap-1.5">
                      <label className={`flex cursor-pointer items-center gap-1.5 text-sm font-medium ${isDefault ? 'text-primary' : ''} ${r.maintained ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={r.maintained ? t('plat.setDefault') : t('plat.disabledValue')}>
                        <input
                          type="radio"
                          name={`model-${p.platformKey}`}
                          className="h-3.5 w-3.5 accent-primary"
                          checked={isDefault}
                          disabled={!r.maintained && !isDefault}
                          onChange={() => { if (r.maintained) { p.onClearErr(); p.onSave(rows, r.name) } }}
                        />
                        <span className="whitespace-nowrap">{r.name}</span>
                      </label>
                      {isDefault && <Badge variant="outline" className="shrink-0 text-[10px]">{t('plat.current')}</Badge>}
                      {!r.maintained && <Badge variant="muted" className="shrink-0 text-[10px]">{t('plat.disabledValue')}</Badge>}
                      <label className="flex items-center gap-0.5 text-[10px]">
                        <input
                          type="checkbox"
                          className="h-3 w-3"
                          checked={r.maintained}
                          onChange={(e) => {
                            const checked = e.target.checked
                            if (!checked && isDefault) { p.onErr(t('plat.errDisabledCurrent')); return }
                            p.onClearErr()
                            const next = rows.map((x) => (x.name === r.name ? { ...x, maintained: checked } : x))
                            p.onRowChange(next)
                            p.onSave(next, defaultModel)
                          }}
                        />
                        <span className={r.maintained ? '' : 'text-destructive'}>{t('plat.maintained')}</span>
                      </label>
                      {r.speed && (
                        <Badge variant={r.speed === 'fast' ? 'success' : r.speed === 'slow' ? 'warning' : 'muted'} className="shrink-0 text-[10px]">
                          {r.speed}
                        </Badge>
                      )}
                    </div>
                    <Input
                      className="h-7 min-w-[140px] flex-1 text-xs"
                      placeholder={t('plat.descPlaceholder')}
                      value={r.desc}
                      onChange={(e) => p.onRowChange(rows.map((x) => (x.name === r.name ? { ...x, desc: e.target.value } : x)))}
                      onBlur={() => p.onSave(rows, defaultModel)}
                    />
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 w-7 p-0"
                      title={t('plat.rename')}
                      onClick={() => { p.setRenaming(r.name); p.setRenameText(r.name) }}
                    >
                      <Pencil className="h-3.5 w-3.5" />
                    </Button>
                    <Button
                      variant="ghost"
                      size="sm"
                      className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                      title={rows.length <= 1 ? t('plat.deleteLastHint') : t('plat.delete')}
                      onClick={() => p.onDrop(r.name)}
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </Button>
                  </>
                )}
              </div>
            )
          })}
        </div>

        {p.adding && (
          <div className="flex items-center gap-2 rounded-lg border border-dashed px-3 py-2">
            <Input
              className="h-8 w-40"
              placeholder={t('plat.namePlaceholder')}
              value={p.newName}
              autoFocus
              onChange={(e) => p.setNewName(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') p.onAdd()
                if (e.key === 'Escape') { p.setAdding(false); p.setNewName('') }
              }}
            />
            <Button size="sm" className="h-8" onClick={p.onAdd} disabled={busy}>{t('plat.add')}</Button>
            <Button variant="ghost" size="sm" className="h-8" onClick={() => { p.setAdding(false); p.setNewName('') }}>{t('plat.cancel')}</Button>
          </div>
        )}
      </section>
  )
}
