import { useState } from 'react'
import { KeyRound, Trash2 } from 'lucide-react'
import { api, type PlatformCookieInfo } from '@/lib/api'
import { t } from '@/lib/i18n'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'

type VaultInfo = { name: string; count: number; mtime: number }

interface Props {
  /** 可选平台（保险箱按平台存快照） */
  plats: PlatformCookieInfo[]
  /** 切换/删除后通知父级刷新登录态 */
  onChanged: () => void
}

/** Cookie 保险箱：单平台多账号命名快照 + 替换式切换（自带状态）。 */
export default function VaultPanel({ plats, onChanged }: Props) {
  const [vaultKey, setVaultKey] = useState<string>('')
  const [vaultName, setVaultName] = useState('')
  const [vaults, setVaults] = useState<VaultInfo[]>([])

  const loadVaults = async (key: string) => {
    if (!key) { setVaults([]); return }
    const r = await api.vaultList(key)
    setVaults(r.vaults ?? [])
  }

  return (
    <div className="mt-6 rounded-lg border p-4">
      <h3 className="mb-1 flex items-center gap-2 text-sm font-semibold">
        <KeyRound className="h-4 w-4" /> {t('login.vaultTitle')}
      </h3>
      <p className="mb-3 text-xs text-muted-foreground">
        {t('login.vaultHint')}
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Select
          value={vaultKey}
          onChange={(e) => { setVaultKey(e.target.value); loadVaults(e.target.value) }}
        >
          <option value="">{t('login.vaultPick')}</option>
          {plats.map((p) => <option key={p.platform} value={p.platform}>{p.name || p.platform}</option>)}
        </Select>
        <Input
          className="h-9 w-40"
          placeholder={t('login.vaultNamePh')}
          value={vaultName}
          onChange={(e) => setVaultName(e.target.value)}
        />
        <Button size="sm" disabled={!vaultKey || !vaultName} onClick={async () => {
          const r = await api.vaultSave(vaultKey, vaultName)
          alert(t('login.vaultSaved').replace('{key}', vaultKey).replace('{name}', vaultName).replace('{count}', String(r.count)))
          setVaultName('')
          loadVaults(vaultKey)
          onChanged()
        }}>{t('login.vaultSave')}</Button>
      </div>
      {vaultKey && <div className="mt-3 space-y-1.5">
        {vaults.length === 0 && <p className="text-xs text-muted-foreground">{t('login.vaultNone')}</p>}
        {vaults.map((v) => (
          <div key={v.name} className="flex items-center justify-between rounded-md bg-muted/40 px-3 py-2 text-sm">
            <span>{v.name} <span className="text-xs text-muted-foreground">({v.count} cookie · {new Date(v.mtime * 1000).toLocaleString()})</span></span>
            <div className="flex gap-1.5">
              <Button size="sm" variant="outline" onClick={async () => {
                if (!window.confirm(t('login.vaultSwitchConfirm').replace('{key}', vaultKey).replace('{name}', v.name))) return
                const r = await api.vaultSwitch(vaultKey, v.name)
                if (r.ok) alert(t('login.vaultSwitched').replace('{name}', v.name).replace('{removed}', String(r.removed)).replace('{loaded}', String(r.loaded)))
                else alert(t('login.vaultSwitchFailed') + r.error)
                onChanged()
              }}>{t('login.vaultSwitch')}</Button>
              <Button size="sm" variant="ghost" onClick={async () => {
                await api.vaultDelete(vaultKey, v.name)
                loadVaults(vaultKey)
              }}><Trash2 className="h-3.5 w-3.5" /></Button>
            </div>
          </div>
        ))}
      </div>}
    </div>
  )
}
