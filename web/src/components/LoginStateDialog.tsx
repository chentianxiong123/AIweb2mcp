import { useEffect, useState } from 'react'
import {
  ChevronDown,
  ChevronRight,
  Download,
  Upload,
  Trash2,
  Plus,
  RefreshCw,
  KeyRound,
} from 'lucide-react'
import { api, type PlatformCookieInfo } from '@/lib/api'
import { t, useLang } from '@/lib/i18n'
import VaultPanel from '@/components/platform/VaultPanel'
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'

interface Props {
  open: boolean
  onOpenChange: (o: boolean) => void
}

/**
 * 细颗粒度登录态面板（弹窗）。
 * 列表：每平台 cookie 数 → 展开看 cookie 明细 → 可逐个删除 / 手动加 cookie。
 * 支持 per-platform 导出/导入（不整包）。
 */
export default function LoginStateDialog({ open, onOpenChange }: Props) {
  useLang()
  const [plats, setPlats] = useState<PlatformCookieInfo[]>([])
  const [expanded, setExpanded] = useState<string | null>(null)
  const [addKey, setAddKey] = useState<string | null>(null)
  const [n, setN] = useState('')
  const [v, setV] = useState('')
  const [d, setD] = useState('')
  const [busy, setBusy] = useState(false)
  // Cookie 保险箱：单平台多账号命名快照 + 替换式切换


  const load = async () => {
    setBusy(true)
    try {
      const r = await api.statePlatforms()
      setPlats(r.platforms ?? [])
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (open) load()
  }, [open])

  const doExport = async (key: string) => {
    const r = await api.exportPlatform(key)
    alert(t('login.exported').replace('{key}', key).replace('{count}', String(r.count)).replace('{path}', r.path))
  }

  const doImport = async (key: string) => {
    const r = await api.importPlatform(key)
    alert(r.ok ? t('login.imported').replace('{count}', String(r.count)) : t('login.importFailed') + r.error)
    load()
  }

  const doDel = async (key: string, name: string, domain: string) => {
    await api.cookieDelete(key, name, domain)
    load()
  }

  const doAdd = async () => {
    if (!addKey) return
    await api.cookieAdd(addKey, n, v, d)
    setN('')
    setV('')
    setD('')
    setAddKey(null)
    load()
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-3xl">
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            <KeyRound className="h-5 w-5" /> {t('login.title')}
          </DialogTitle>
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            onClick={load}
            disabled={busy}
          >
            <RefreshCw className={`h-4 w-4 ${busy ? 'animate-spin' : ''}`} /> {t('login.refresh')}
          </Button>
        </DialogHeader>

        <div className="max-h-[60vh] overflow-y-auto pr-1">
          {plats.length === 0 && !busy && (
            <div className="py-10 text-center text-sm text-muted-foreground">{t('login.loading')}</div>
          )}
          {plats.map((p) => {
            const isOpen = expanded === p.platform
            return (
              <div key={p.platform} className="mb-2 rounded-lg border">
                <div className="flex items-center gap-2 p-3">
                  <button
                    className="flex items-center gap-1.5 text-sm font-medium"
                    onClick={() => setExpanded(isOpen ? null : p.platform)}
                  >
                    {isOpen ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
                    {p.name}
                  </button>
                  <span className="text-xs text-muted-foreground">{p.host}</span>
                  <Badge variant={p.count > 0 ? 'success' : 'muted'}>{t('login.cookieCount').replace('{count}', String(p.count))}</Badge>
                  <div className="ml-auto flex gap-1.5">
                    <Button variant="outline" size="sm" className="gap-1" onClick={() => doExport(p.platform)}>
                      <Download className="h-3.5 w-3.5" /> {t('login.export')}
                    </Button>
                    <Button variant="outline" size="sm" className="gap-1" onClick={() => doImport(p.platform)}>
                      <Upload className="h-3.5 w-3.5" /> {t('login.import')}
                    </Button>
                  </div>
                </div>

                {isOpen && (
                  <div className="border-t px-3 pb-3 pt-2">
                    {p.cookies.length === 0 ? (
                      <div className="py-4 text-center text-xs text-muted-foreground">{t('login.noCookies')}</div>
                    ) : (
                      <Table>
                        <TableHeader>
                          <TableRow>
                            <TableHead>{t('login.colName')}</TableHead>
                            <TableHead>{t('login.colDomain')}</TableHead>
                            <TableHead>{t('login.colValueLen')}</TableHead>
                            <TableHead>{t('login.colExpires')}</TableHead>
                            <TableHead />
                          </TableRow>
                        </TableHeader>
                        <TableBody>
                          {p.cookies.map((c) => (
                            <TableRow key={`${c.domain}/${c.name}`}>
                              <TableCell className="font-mono text-xs">{c.name}</TableCell>
                              <TableCell className="text-xs text-muted-foreground">{c.domain}</TableCell>
                              <TableCell className="text-xs">{c.value_len}</TableCell>
                              <TableCell className="text-xs text-muted-foreground">
                                {c.expires && c.expires > 0
                                  ? new Date(c.expires * 1000).toLocaleDateString()
                                  : t('login.session')}
                              </TableCell>
                              <TableCell>
                                <Button
                                  variant="ghost"
                                  size="sm"
                                  className="h-7 w-7 p-0 text-destructive hover:text-destructive"
                                  onClick={() => doDel(p.platform, c.name, c.domain)}
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </Button>
                              </TableCell>
                            </TableRow>
                          ))}
                        </TableBody>
                      </Table>
                    )}

                    {/* 加 cookie */}
                    {addKey !== p.platform ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="mt-2 gap-1 text-muted-foreground"
                        onClick={() => {
                          setAddKey(p.platform)
                          setD(p.host)
                        }}
                      >
                        <Plus className="h-3.5 w-3.5" /> {t('login.addCookieBtn')}
                      </Button>
                    ) : (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5">
                        <Input
                          className="h-8 w-[130px]"
                          placeholder={t('login.phName')}
                          value={n}
                          onChange={(e) => setN(e.target.value)}
                        />
                        <Input
                          className="h-8 w-[130px]"
                          placeholder={t('login.phValue')}
                          value={v}
                          onChange={(e) => setV(e.target.value)}
                        />
                        <Input
                          className="h-8 w-[150px]"
                          placeholder={t('login.phDomain')}
                          value={d}
                          onChange={(e) => setD(e.target.value)}
                        />
                        <Button size="sm" className="h-8" onClick={doAdd}>
                          {t('login.save')}
                        </Button>
                        <Button
                          variant="ghost"
                          size="sm"
                          className="h-8"
                          onClick={() => setAddKey(null)}
                        >
                          {t('login.cancel')}
                        </Button>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>

        {/* Cookie 保险箱：单平台多账号命名快照 + 替换式切换 */}
        <VaultPanel plats={plats} onChanged={load} />
      </DialogContent>
    </Dialog>
  )
}
