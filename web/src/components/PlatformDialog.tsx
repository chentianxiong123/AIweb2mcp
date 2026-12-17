import { useEffect, useState } from 'react'
import { api, type Platform, type PlatformModels } from '@/lib/api'
import { Badge } from '@/components/ui/badge'
import { t, useLang } from '@/lib/i18n'
import ModelsSection, { type ModelRow } from '@/components/platform/ModelsSection'
import OptionsSection, { type OptionRow } from '@/components/platform/OptionsSection'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'

interface Props {
  platform: Platform | null
  open: boolean
  onOpenChange: (o: boolean) => void
  refresh: () => void
}

export default function PlatformDialog({ platform, open, onOpenChange, refresh }: Props) {
  useLang()
  const [rows, setRows] = useState<ModelRow[]>([])
  const [optRows, setOptRows] = useState<OptionRow[]>([])
  const [defaultModel, setDefaultModel] = useState('')
  const [renaming, setRenaming] = useState<string | null>(null)
  const [renameText, setRenameText] = useState('')
  const [adding, setAdding] = useState(false)
  const [newName, setNewName] = useState('')
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const key = platform?.key ?? ''

  const load = async () => {
    if (!key) return
    setBusy(true)
    setErr('')
    try {
      const m = await api.platformModels(key)
      const list = m.list.map((name) => ({
        name,
        desc: m.meta?.[name]?.desc ?? '',
        speed: m.meta?.[name]?.speed ?? '',
        maintained: (m.maintained ?? []).includes(name),
      }))
      setRows(list)
      setDefaultModel(m.default || list[0]?.name || '')
      const o = await api.platformOptions(key)
      setOptRows(Object.entries(o).map(([name, cfg]) => ({
        name,
        type: cfg.type === 'single' ? 'single' as const : 'toggle' as const,
        list: cfg.list ?? [],
        default: cfg.default ?? '',
        maintained: cfg.maintained ?? [],
      })))
    } catch (e) {
      setErr(t('plat.loadFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (open && key) {
      setMsg('')
      setRenaming(null)
      setAdding(false)
      load()
    }
  }, [open, key])

  const saveModels = async (next: ModelRow[], nextDefault: string) => {
    if (!key) return
    setBusy(true)
    setErr('')
    try {
      const meta: Record<string, { desc: string; speed: string }> = {}
      for (const r of next) meta[r.name] = { desc: r.desc, speed: r.speed }
      await api.savePlatformModels(key, {
        list: next.map((r) => r.name),
        default: nextDefault,
        maintained: next.filter((r) => r.maintained).map((r) => r.name),
        meta,
      })
      setRows(next)
      setDefaultModel(nextDefault)
      setMsg(t('plat.saved'))
      refresh()
    } catch (e) {
      setErr(t('plat.saveFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doRename = async (old: string) => {
    const nn = renameText.trim()
    if (!nn || nn === old) {
      setRenaming(null)
      return
    }
    setBusy(true)
    setErr('')
    try {
      await api.renamePlatformModel(key, old, nn)
      const next = rows.map((r) => (r.name === old ? { ...r, name: nn } : r))
      setRows(next)
      if (defaultModel === old) setDefaultModel(nn)
      setRenaming(null)
      setRenameText('')
      setMsg(t('plat.renamed').replace('{name}', nn))
      refresh()
    } catch (e) {
      setErr(t('plat.renameFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doDrop = async (name: string) => {
    if (!confirm(t('plat.deleteConfirm').replace('{name}', name))) return
    setBusy(true)
    setErr('')
    try {
      await api.dropPlatformModel(key, name)
      const next = rows.filter((r) => r.name !== name)
      setRows(next)
      if (defaultModel === name) setDefaultModel(next[0]?.name ?? '')
      setMsg(t('plat.deleted').replace('{name}', name))
      refresh()
    } catch (e) {
      setErr(t('plat.deleteFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const doAdd = async () => {
    const n = newName.trim()
    if (!n) return
    if (rows.some((r) => r.name === n)) {
      setErr(t('plat.exists').replace('{name}', n))
      return
    }
    await saveModels([...rows, { name: n, desc: '', speed: '', maintained: true }], defaultModel || n)
    setNewName('')
    setAdding(false)
  }

  const saveOptions = async (next: OptionRow[]) => {
    if (!key) return
    // 禁用值拦截：默认选中了未维护值 → 不落盘（后端同口径再校验一次）
    for (const o of next) {
      if (o.default && o.maintained.length > 0 && !o.maintained.includes(o.default)) {
        setErr(t('plat.errDisabledDefault').replace('{name}', o.name))
        return
      }
    }
    setBusy(true)
    setErr('')
    try {
      await api.savePlatformOptions(key, {
        options: next.map((o) => ({
          name: o.name.trim(),
          type: o.type,
          list: o.list.map((x) => x.trim()).filter(Boolean),
          default: o.default,
          maintained: o.maintained,
        })),
      })
      setOptRows(next)
      setMsg(t('plat.saved'))
      refresh()
    } catch (e) {
      setErr(t('plat.saveFailed') + (e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  if (!platform) return null

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {platform.name}
            <span className="text-xs font-normal text-muted-foreground">{platform.key}</span>
          </DialogTitle>
          <DialogDescription className="break-all">{platform.url}</DialogDescription>
          <div className="ml-auto flex gap-1.5">
            <Badge variant={platform.logged_in ? 'success' : 'muted'}>
              {platform.logged_in ? t('plat.loggedInBadge') : t('plat.loggedOutBadge')}
            </Badge>
            <Badge variant={platform.enabled ? 'success' : 'muted'}>
              {platform.enabled ? t('plat.enabledBadge') : t('plat.disabledBadge')}
            </Badge>
          </div>
        </DialogHeader>

        {err && <div className="rounded-md border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-destructive">{err}</div>}
        {msg && !err && <div className="rounded-md border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-sm text-emerald-400">{msg}</div>}

        {/* ---- 支持的模式 ---- */}
        <ModelsSection
          platformKey={platform?.key ?? ''}
          rows={rows}
          defaultModel={defaultModel}
          busy={busy}
          renaming={renaming}
          renameText={renameText}
          adding={adding}
          newName={newName}
          setRenaming={setRenaming}
          setRenameText={setRenameText}
          setAdding={setAdding}
          setNewName={setNewName}
          setDefaultModel={setDefaultModel}
          onRename={doRename}
          onDrop={doDrop}
          onAdd={doAdd}
          onSave={saveModels}
          onRowChange={setRows}
          onClearErr={() => setErr('')}
          onErr={setErr}
        />

        <OptionsSection
          platformKey={platform?.key ?? ''}
          rows={optRows}
          busy={busy}
          onSave={saveOptions}
          onAdd={() => {
            const n = prompt(t('plat.optionNamePrompt'))
            if (!n) return
            saveOptions([...optRows, { name: n, type: 'toggle', list: ['开', '关'], default: '关', maintained: ['开', '关'] }])
          }}
          onErr={setErr}
          onClearErr={() => setErr('')}
        />
      </DialogContent>
    </Dialog>
  )
}

export type { PlatformModels }
