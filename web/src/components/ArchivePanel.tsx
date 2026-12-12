import { Fragment, useCallback, useEffect, useState } from 'react'
import { Archive, Download, Play, RefreshCw, ChevronRight } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { api, type ArchiveJob, type ArchiveRecord, type GateStatus } from '@/lib/api'
import { t, useLang } from '@/lib/i18n'

interface Props {
  gate: GateStatus | null
  refresh: () => void
}

/** 归档面板：一个 session 一个 session 抓，导出 JSONL（含搜索记录）。 */
export default function ArchivePanel({ gate, refresh }: Props) {
  useLang()
  const [platforms, setPlatforms] = useState<string[]>([])
  const [platform, setPlatform] = useState('')
  const [limit, setLimit] = useState('1')
  const [jobs, setJobs] = useState<ArchiveJob[]>([])
  const [records, setRecords] = useState<ArchiveRecord[]>([])
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const [expanded, setExpanded] = useState<string>('')

  const load = useCallback(async () => {
    try {
      const st = await api.archiveStatus()
      setJobs(st.jobs || [])
      const recs = await api.archiveRecords(platform, 50)
      setRecords(recs)
    } catch (e) {
      console.error('加载归档状态失败', e)
    }
  }, [platform])

  useEffect(() => {
    api.archivePlatforms().then((d) => {
      setPlatforms(d.platforms || [])
      if (d.platforms?.length && !platform) setPlatform(d.platforms[0])
    }).catch((e) => console.error('加载归档平台失败', e))
  }, [platform])

  useEffect(() => {
    load()
    const iv = setInterval(load, 5000)
    return () => clearInterval(iv)
  }, [load])

  const busyOther = gate ? gate.busy !== 'idle' : false
  const archiving = gate?.busy === 'archive'

  const start = async () => {
    setBusy(true)
    setMsg('')
    try {
      const r = await api.archiveStart(platform, Number(limit) || 0)
      setMsg(t('archive.started').replace('{job}', r.job_id))
      refresh()
      load()
    } catch (e: any) {
      setMsg(t('archive.startFailed') + (e?.message || e))
    } finally {
      setBusy(false)
    }
  }

  const exportArchive = async () => {
    try {
      const txt = await api.archiveExport(platform, 'jsonl')
      const blob = new Blob([txt], { type: 'application/x-ndjson' })
      const a = document.createElement('a')
      a.href = URL.createObjectURL(blob)
      a.download = `${platform || 'archive'}-${new Date().toISOString().slice(0, 10)}.jsonl`
      a.click()
      URL.revokeObjectURL(a.href)
    } catch (e) {
      setMsg(t('archive.exportFailed') + ((e as Error)?.message || e))
    }
  }

  return (
    <div className="space-y-5">
      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Archive className="h-4 w-4" /> {t('archive.title')}
        </CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <label className="text-sm">
              <div className="mb-1 text-xs text-muted-foreground">{t('archive.platform')}</div>
              <Select
                value={platform}
                onChange={(e) => setPlatform(e.target.value)}>
                {platforms.length === 0 && <option value="">{t('archive.noPlatform')}</option>}
                {platforms.map((p) => <option key={p} value={p}>{p}</option>)}
              </Select>
            </label>
            <label className="text-sm">
              <div className="mb-1 text-xs text-muted-foreground">{t('archive.limit')}</div>
              <Input className="w-28" value={limit}
                onChange={(e) => setLimit(e.target.value)} />
            </label>
            <Button onClick={start} disabled={busy || busyOther || !platform}>
              <Play className="h-3.5 w-3.5" /> {t('archive.start')}
            </Button>
            <Button variant="outline" onClick={exportArchive} disabled={!records.length}>
              <Download className="h-3.5 w-3.5" /> {t('archive.export')}
            </Button>
            <Button variant="ghost" size="sm" onClick={load}>
              <RefreshCw className="h-3.5 w-3.5" /> {t('archive.refresh')}
            </Button>
          </div>

          {busyOther && !archiving && (
            <p className="text-xs text-amber-400">
              {t('archive.busyOther').replace('{busy}', gate?.busy ?? '')}
            </p>
          )}
          {msg && <p className="text-xs text-muted-foreground">{msg}</p>}

          {jobs.length > 0 && (
            <div className="space-y-1">
              {jobs.slice(0, 3).map((j) => (
                <div key={j.job_id} className="flex items-center gap-2 text-xs">
                  <Badge variant={j.status === 'done' ? 'success' : j.status === 'failed' ? 'destructive' : 'warning'}>
                    {j.status}
                  </Badge>
                  <span className="font-mono text-muted-foreground">{j.job_id}</span>
                  <span className="text-muted-foreground">
                    {t('archive.jobProgress')
                      .replace('{platform}', j.platform)
                      .replace('{total}', String(j.total)).replace('{done}', String(j.done))
                      .replace('{skipped}', String(j.skipped)).replace('{failed}', String(j.failed))}
                    {j.stage ? ` · ${j.stage}` : ''}
                  </span>
                  {j.error && <span className="text-destructive">{j.error}</span>}
                </div>
              ))}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle className="flex items-center gap-2">
          <Archive className="h-4 w-4" /> {t('archive.records').replace('{count}', String(records.length))}
        </CardTitle></CardHeader>
        <CardContent>
          {records.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">{t('archive.noRecords')}</p>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t('archive.colTitle')}</TableHead>
                    <TableHead>{t('archive.colPlatform')}</TableHead>
                    <TableHead>{t('archive.colMessages')}</TableHead>
                    <TableHead>{t('archive.colSources')}</TableHead>
                    <TableHead>{t('archive.colThinking')}</TableHead>
                    <TableHead>{t('archive.colAnswerLen')}</TableHead>
                    <TableHead>{t('archive.colExtract')}</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {records.map((r) => {
                    const key = `${r.platform}-${r.session_id}`;
                    const isOpen = expanded === key;
                    const msgs = r.messages || [];
                    const totalSrc = msgs.reduce((a, m) => a + (m.sources?.length || 0), 0);
                    return (
                      <Fragment key={key}>
                        <TableRow className="cursor-pointer" onClick={() => setExpanded(isOpen ? '' : key)}>
                          <TableCell className="max-w-[200px] truncate" title={r.title}>
                            <span className="inline-flex items-center gap-1">
                              <ChevronRight className={`h-3 w-3 shrink-0 transition-transform ${isOpen ? 'rotate-90' : ''}`} />
                              {r.title || '—'}
                            </span>
                          </TableCell>
                          <TableCell>{r.platform}</TableCell>
                          <TableCell>{r.extraction?.message_count ?? msgs.length}</TableCell>
                          <TableCell>{(totalSrc || r.extraction?.source_count) || 0}</TableCell>
                          <TableCell>{msgs.reduce((a, m) => a + (m.thinking?.length || 0), 0)}</TableCell>
                          <TableCell>{msgs.reduce((a, m) => a + (m.content?.length || 0), 0)}</TableCell>
                          <TableCell className="text-xs text-muted-foreground">
                            {r.extraction?.source || '—'}
                            {r.extraction?.complete === false ? t('archive.partial') : ''}
                          </TableCell>
                        </TableRow>
                        {isOpen && (
                          <TableRow className="bg-muted/30">
                            <TableCell colSpan={7} className="p-3">
                              <div className="space-y-3">
                                {msgs.map((m, i) => {
                                  const srcs = m.sources || [];
                                  const think = m.thinking || [];
                                  return (
                                    <div key={i} className="text-xs">
                                      <div className="flex items-center gap-2 mb-1">
                                        <Badge variant={m.role === 'user' ? 'secondary' : 'default'} className="text-[10px] px-1.5 py-0">
                                          {m.role}
                                        </Badge>
                                        <span className="text-muted-foreground line-clamp-1">{(m.content || '').slice(0, 80)}</span>
                                      </div>
                                      {think.length > 0 && (
                                        <div className="ml-3 text-muted-foreground">
                                          🧠 {think.length} thinking segments
                                        </div>
                                      )}
                                      {srcs.length > 0 && (
                                        <div className="ml-3 mt-1 space-y-0.5">
                                          {srcs.map((s, j) => (
                                            <div key={j} className="flex items-center gap-1">
                                              <span className="text-amber-400">📎</span>
                                              {s.title ? (
                                                s.url ? (
                                                  <a href={s.url} target="_blank" rel="noopener noreferrer"
                                                     className="text-blue-400 hover:underline truncate max-w-[300px]">
                                                    {s.title}
                                                  </a>
                                                ) : (
                                                  <span className="truncate max-w-[300px]">{s.title}</span>
                                                )
                                              ) : (
                                                <span className="text-muted-foreground truncate max-w-[300px]">
                                                  {s.url || s.snippet || s.title || 'source'}
                                                </span>
                                              )}
                                              {s.date && <span className="text-muted-foreground">· {s.date}</span>}
                                            </div>
                                          ))}
                                        </div>
                                      )}
                                    </div>
                                  );
                                })}
                              </div>
                            </TableCell>
                          </TableRow>
                        )}
                      </Fragment>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
