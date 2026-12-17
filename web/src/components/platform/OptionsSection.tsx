import { Plus, Trash2 } from 'lucide-react'
import { t } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'

/** 一个选型维度行：type=toggle（可叠加开关）| single（维度内互斥单选范围） */
export interface OptionRow {
  name: string
  type: 'toggle' | 'single'
  list: string[]
  default: string
  maintained: string[]
}

interface Props {
  /** 平台 key（radio name 用） */
  platformKey: string
  rows: OptionRow[]
  busy: boolean
  onSave: (rows: OptionRow[]) => void
  onAdd: () => void
  onErr: (msg: string) => void
  onClearErr: () => void
}

export default function OptionsSection(p: Props) {
  const { rows, busy } = p
  return (
  <section className="space-y-2 border-t pt-3">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold">{t('plat.optionsTitle')}</h3>
          <Button
            variant="outline" size="sm" className="gap-1"
            onClick={() => {
              const n = prompt(t('plat.optionNamePrompt'))
              if (!n) return
              p.onSave([...rows, { name: n, type: 'toggle', list: ['开', '关'], default: '关', maintained: ['开', '关'] }])
            }}
            disabled={busy}
          >
            <Plus className="h-3.5 w-3.5" /> {t('plat.add')}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">{t('plat.optionsHint')}</p>
        {rows.length === 0 ? (
          <div className="rounded-md border border-dashed py-4 text-center text-xs text-muted-foreground">
            {t('plat.noModels')}
          </div>
        ) : (
        <div className="space-y-1.5">
          {rows.map((o) => (
            <div key={o.name} className="space-y-2 rounded-lg border px-3 py-2">
              <div className="flex flex-wrap items-center gap-2">
                <Input className="h-7 w-32 text-xs" value={o.name} disabled title={o.name} />
                <Select className="h-7 px-1 text-xs" value={o.type}
                  onChange={(e) => p.onSave(rows.map((x) => x.name === o.name ? { ...x, type: e.target.value as OptionRow['type'] } : x))}
                >
                  <option value="toggle">{t('plat.optToggle')}</option>
                  <option value="single">{t('plat.optSingle')}</option>
                </Select>
                <Input
                  className="h-7 min-w-[100px] flex-1 text-xs"
                  placeholder={t('plat.optionValuesPlaceholder')}
                  value={o.list.join(', ')}
                  onChange={(e) => {
                    const list = e.target.value.split(',').map((x) => x.trim()).filter(Boolean)
                    p.onSave(rows.map((x) => x.name === o.name
                      ? { ...x, list, default: list.includes(x.default) ? x.default : (list[0] ?? ''), maintained: x.maintained.filter((v) => list.includes(v)) }
                      : x))
                  }}
                />
                <Button
                  variant="ghost" size="sm" className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                  title={t('plat.delete')}
                  onClick={() => p.onSave(rows.filter((x) => x.name !== o.name))}
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </Button>
              </div>
              {o.type === 'toggle' ? (
                <div className="flex flex-wrap items-center gap-3 pl-1">
                  {o.list.map((v) => {
                    const m = o.maintained.includes(v)
                    const active = o.default === v
                    return (
                      <span key={v} className="flex items-center gap-1.5 text-xs">
                        <label className={`flex cursor-pointer items-center gap-1 ${m ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={m ? '' : t('plat.disabledValue')}>
                          <input
                            type="radio"
                            name={`opt-${p.platformKey}-${o.name}`}
                            className="h-3 w-3 accent-primary"
                            checked={active}
                            disabled={!m && !active}
                            onChange={() => { if (m) p.onSave(rows.map((x) => x.name === o.name ? { ...x, default: v } : x)) }}
                          />
                          <span className={active ? 'font-medium text-primary' : ''}>{v}</span>
                        </label>
                        <label className="flex items-center gap-0.5 text-[10px] text-muted-foreground">
                          <input
                            type="checkbox"
                            className="h-3 w-3"
                            checked={m}
                            onChange={(e) => {
                              const checked = e.target.checked
                              if (!checked && active) { p.onErr(t('plat.errDisabledDefault').replace('{name}', o.name)); return }
                              p.onClearErr()
                              const maintained = checked ? [...o.maintained, v] : o.maintained.filter((x) => x !== v)
                              p.onSave(rows.map((x) => x.name === o.name ? { ...x, maintained } : x))
                            }}
                          />
                          {t('plat.maintained')}
                        </label>
                        {!m && <Badge variant="muted" className="text-[10px]">{t('plat.disabledValue')}</Badge>}
                      </span>
                    )
                  })}
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-3 pl-1" role="radiogroup" aria-label={o.name}>
                  {o.list.map((v) => {
                    const m = o.maintained.includes(v)
                    const active = o.default === v
                    return (
                      <span key={v} className="flex items-center gap-1.5 text-xs">
                        <label className={`flex cursor-pointer items-center gap-1 ${m ? '' : 'cursor-not-allowed text-muted-foreground'}`} title={m ? '' : t('plat.disabledValue')}>
                          <input
                            type="radio"
                            name={`opt-${p.platformKey}-${o.name}`}
                            className="h-3.5 w-3.5 accent-primary"
                            checked={active}
                            disabled={!m && !active}
                            onChange={() => { if (m) p.onSave(rows.map((x) => x.name === o.name ? { ...x, default: v } : x)) }}
                          />
                          <span className={active ? 'font-medium text-primary' : ''}>{v}</span>
                        </label>
                        <label className="flex items-center gap-0.5 text-[10px] text-muted-foreground">
                          <input
                            type="checkbox"
                            className="h-3 w-3"
                            checked={m}
                            onChange={(e) => {
                              const checked = e.target.checked
                              if (!checked && active) { p.onErr(t('plat.errDisabledDefault').replace('{name}', o.name)); return }
                              p.onClearErr()
                              const maintained = checked ? [...o.maintained, v] : o.maintained.filter((x) => x !== v)
                              p.onSave(rows.map((x) => x.name === o.name ? { ...x, maintained } : x))
                            }}
                          />
                          {t('plat.maintained')}
                        </label>
                        {!m && <Badge variant="muted" className="text-[10px]">{t('plat.disabledValue')}</Badge>}
                      </span>
                    )
                  })}
                </div>
              )}
            </div>
          ))}
        </div>
        )}
      </section>
  )
}
