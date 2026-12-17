import { useCallback, useEffect, useState } from 'react'
import { t, useLang } from '@/lib/i18n'
import { Copy, Download, RefreshCw, ScrollText, Search, Trash2 } from 'lucide-react'
import { api, type TaskClearReq, type TaskLog, type TaskPage } from '@/lib/api'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from '@/components/ui/table'
import { Input } from '@/components/ui/input'
import { Select } from '@/components/ui/select'
import { Pagination } from '@/components/ui/pagination'
import { ListState } from '@/components/ui/list-state'
import AdvancedFilters from '@/components/tasks/AdvancedFilters'
import ClearTasksDialog from '@/components/tasks/ClearTasksDialog'

export default function TasksPanel() {
  useLang()
  // 任务记录：服务端分页/筛选/搜索/排序（默认最近 50 条，不再前端拉 200 条本地切页）
  const [data, setData] = useState<TaskPage | null>(null)
  const [loading, setLoading] = useState(true)
  const [loadErr, setLoadErr] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(50)
  const [fPlatform, setFPlatform] = useState('')
  const [fStatus, setFStatus] = useState('')
  const [onlyErr, setOnlyErr] = useState(false)
  const [q, setQ] = useState('')
  const [range, setRange] = useState('')  // '' 全部 | 3600 | 86400 | 604800（秒）
  const [fromDate, setFromDate] = useState('')
  const [toDate, setToDate] = useState('')
  const [fClient, setFClient] = useState('')
  const [fModel, setFModel] = useState('')
  const [fConsumer, setFConsumer] = useState('')
  const [minDur, setMinDur] = useState('')  // 秒
  const [showAdvanced, setShowAdvanced] = useState(false)
  const [sort, setSort] = useState<'ts' | 'duration_ms'>('ts')
  const [order, setOrder] = useState<'asc' | 'desc'>('desc')
  const [expanded, setExpanded] = useState<string | null>(null)
  const [clearOpen, setClearOpen] = useState(false)
  const [clearMode, setClearMode] = useState<'filtered' | 'before' | 'all'>('filtered')
  const [clearBeforeDate, setClearBeforeDate] = useState('')
  const [clearConfirm, setClearConfirm] = useState('')
  const [clearPreview, setClearPreview] = useState<{ matched: number; total: number } | null>(null)
  const [clearBusy, setClearBusy] = useState(false)
  const [clearErr, setClearErr] = useState('')

  const status = onlyErr ? 'error' : fStatus
  const since = fromDate ? Math.floor(new Date(fromDate + 'T00:00:00').getTime() / 1000)
    : range ? Date.now() / 1000 - Number(range) : 0
  const until = toDate ? Math.floor(new Date(toDate + 'T23:59:59').getTime() / 1000) : 0
  const minDurationMs = minDur ? Math.round(Number(minDur) * 1000) : 0
  const hasFilter = !!(fPlatform || status || q.trim() || since || until || fClient || fConsumer || fModel || minDurationMs)

  const filters = { status, platform: fPlatform, q, since, until, clientName: fClient, consumer: fConsumer, model: fModel, minDurationMs }

  const load = useCallback(async () => {
    setLoading(true)
    try {
      const r = await api.tasks({ page, pageSize, ...filters, sort, order })
      setData(r)
      setLoadErr('')
      if (r.page !== page) setPage(r.page)
    } catch (e) {
      setLoadErr((e as Error).message)
    } finally {
      setLoading(false)
    }
  }, [page, pageSize, status, fPlatform, q, since, until, fClient, fConsumer, fModel, minDurationMs, sort, order])

  useEffect(() => { load() }, [load])
  useEffect(() => { setPage(1) }, [fPlatform, status, q, since, until, fClient, fConsumer, fModel, minDurationMs, sort, order, pageSize])

  const reset = () => {
    setFPlatform(''); setFStatus(''); setOnlyErr(false); setQ(''); setRange('')
    setFromDate(''); setToDate(''); setFClient(''); setFModel(''); setFConsumer(''); setMinDur('')
    setSort('ts'); setOrder('desc')
  }

  const stats = data?.stats
  const fstats = data?.filtered_stats
  const platforms = data?.options.platforms ?? []
  const rows = data?.items ?? []
  const errCount = stats?.error ?? 0

  const who = (row: TaskLog) => row.client_name || row.consumer || '—'
  const toggleSort = (field: 'ts' | 'duration_ms') => {
    if (sort === field) setOrder(order === 'asc' ? 'desc' : 'asc')
    else { setSort(field); setOrder('desc') }
  }
  const sortMark = (field: 'ts' | 'duration_ms') =>
    sort === field ? (order === 'asc' ? ' ↑' : ' ↓') : ''
  const copyErr = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text)
      alert(t('tasks.copyOk'))
    } catch { alert(t('tasks.copyErr') + ': ' + text) }
  }
  const doExport = async () => {
    try { await api.tasksExport(filters) } catch (e) { setLoadErr((e as Error).message) }
  }

  const clearReq = (): TaskClearReq => ({
    mode: clearMode,
    before: clearMode === 'before' && clearBeforeDate
      ? Math.floor(new Date(clearBeforeDate + 'T00:00:00').getTime() / 1000) : 0,
    confirm: clearConfirm,
    ...(clearMode === 'filtered' ? filters : {}),
  })
  const loadClearPreview = async () => {
    setClearErr('')
    try { setClearPreview(await api.tasksClearPreview(clearReq())) }
    catch (e) { setClearPreview(null); setClearErr((e as Error).message) }
  }
  const doClear = async () => {
    setClearBusy(true); setClearErr('')
    try {
      const r = await api.tasksClear(clearReq())
      setClearOpen(false)
      setClearPreview(null); setClearConfirm('')
      alert(t('tasks.clearDone').replace('{n}', String(r.deleted)))
      setPage(1)
      await load()
    } catch (e) {
      setClearErr(t('tasks.clearFailed') + (e as Error).message)
    } finally { setClearBusy(false) }
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader className="flex-row flex-wrap items-center justify-between gap-2 space-y-0">
          <CardTitle className="flex flex-wrap items-center gap-2">
            <ScrollText className="h-4 w-4" /> {t('tasks.detail')}
            {stats && (
              <span className="flex items-center gap-1.5 text-xs font-normal text-muted-foreground">
                <Badge variant="secondary" className="tabular-nums">{t('tasks.statTotal')} {stats.total}</Badge>
                <Badge variant="success" className="tabular-nums">{t('tasks.statOk')} {stats.done}</Badge>
                <Badge variant="destructive" className="tabular-nums">{t('tasks.statErr')} {stats.error}</Badge>
              </span>
            )}
          </CardTitle>
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="outline" size="sm" onClick={doExport} disabled={loading}>
              <Download className="h-3.5 w-3.5" /> {t('tasks.export')}
            </Button>
            <Button variant="outline" size="sm" onClick={() => { setClearOpen(true); setClearPreview(null); setClearConfirm(''); setClearErr('') }} disabled={loading}>
              <Trash2 className="h-3.5 w-3.5" /> {t('tasks.clear')}
            </Button>
            <Button variant="outline" size="sm" onClick={load} disabled={loading}>
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? 'animate-spin' : ''}`} /> {t('common.refresh')}
            </Button>
            {hasFilter && <Button variant="ghost" size="sm" onClick={reset}>{t('common.reset')}</Button>}
          </div>
        </CardHeader>
        <CardContent>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
              <Input
                className="h-8 w-[220px] pl-8 text-xs"
                placeholder={t('tasks.searchPh')}
                value={q}
                onChange={(e) => setQ(e.target.value)}
              />
            </div>
            <Select className="h-8 px-2 text-xs" value={fPlatform} onChange={(e) => setFPlatform(e.target.value)}>
              <option value="">{t('tasks.allPlatforms')}</option>
              {platforms.map((p) => <option key={p} value={p}>{p}</option>)}
            </Select>
            <Select className="h-8 px-2 text-xs" value={fStatus} onChange={(e) => { setFStatus(e.target.value); setOnlyErr(false) }}>
              <option value="">{t('tasks.allStatus')}</option>
              {(data?.options.statuses ?? []).map((s) => <option key={s} value={s}>{s}</option>)}
            </Select>
            <label className="flex cursor-pointer items-center gap-1.5 text-xs">
              <input type="checkbox" checked={onlyErr}
                onChange={(e) => { setOnlyErr(e.target.checked); if (e.target.checked) setFStatus('') }} />
              {t('tasks.onlyFailed')}
            </label>
            <Select className="h-8 px-2 text-xs" value={range} disabled={!!fromDate || !!toDate} onChange={(e) => setRange(e.target.value)}>
              <option value="">{t('tasks.range')}</option>
              <option value="3600">{t('tasks.range1h')}</option>
              <option value="86400">{t('tasks.range24h')}</option>
              <option value="604800">{t('tasks.range7d')}</option>
            </Select>
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              {t('tasks.from')}
              <Input type="date" className="h-8 w-[150px] px-2 text-xs" value={fromDate} onChange={(e) => setFromDate(e.target.value)} />
            </label>
            <label className="flex items-center gap-1 text-xs text-muted-foreground">
              {t('tasks.to')}
              <Input type="date" className="h-8 w-[150px] px-2 text-xs" value={toDate} onChange={(e) => setToDate(e.target.value)} />
            </label>
            <Button variant="ghost" size="sm" onClick={() => setShowAdvanced(!showAdvanced)}>
              {t('tasks.advanced')} {showAdvanced ? '▲' : '▼'}
            </Button>
          </div>

          {showAdvanced && (
            <AdvancedFilters
              clients={data?.options.client_names ?? []}
              models={data?.options.models ?? []}
              consumers={data?.options.consumers ?? []}
              client={fClient}
              model={fModel}
              consumer={fConsumer}
              minDuration={minDur}
              onClient={setFClient}
              onModel={setFModel}
              onConsumer={setFConsumer}
              onMinDuration={setMinDur}
            />
          )}

          {fstats && hasFilter && (
            <p className="mb-3 text-xs text-muted-foreground">
              {t('tasks.filtered')}: {t('tasks.statTotal')} {fstats.total} · {t('tasks.statOk')} {fstats.done} · {t('tasks.statErr')} {fstats.error}
              {fstats.total > 0 && <> · {t('tasks.avgDuration')} {(fstats.avg_duration_ms / 1000).toFixed(1)}s · {t('tasks.maxDuration')} {(fstats.max_duration_ms / 1000).toFixed(1)}s</>}
            </p>
          )}

          {loadErr && <p className="mb-3 text-xs text-destructive">{t('tasks.loadFailed')}{loadErr}</p>}

          {loading && rows.length === 0 ? (
            <ListState loading />
          ) : (
            <>
              <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>
                      <button type="button" className="hover:text-foreground" onClick={() => toggleSort('ts')}>
                        {t('tasks.time')}{sortMark('ts')}
                      </button>
                    </TableHead>
                    <TableHead>{t('tasks.downstream')}</TableHead>
                    <TableHead>{t('tasks.platform')}</TableHead>
                    <TableHead>{t('tasks.status')}</TableHead>
                    <TableHead className="hidden lg:table-cell">{t('tasks.errorCol')}</TableHead>
                    <TableHead className="text-right">
                      <button type="button" className="hover:text-foreground" onClick={() => toggleSort('duration_ms')}>
                        {t('tasks.duration')}{sortMark('duration_ms')}
                      </button>
                    </TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {rows.length === 0 ? (
                    <TableRow>
                      <TableCell colSpan={6} className="p-0">
                        <ListState emptyText={hasFilter ? t('tasks.noMatch') : t('tasks.noTasks')} />
                      </TableCell>
                    </TableRow>
                  ) : rows.map((row) => (
                    <>
                      <TableRow key={row.task_id}>
                        <TableCell className="whitespace-nowrap text-muted-foreground">
                          {new Date(row.ts * 1000).toLocaleString()}
                        </TableCell>
                        <TableCell className="whitespace-nowrap" title={row.consumer || ''}>
                          <span className="font-medium">{who(row)}</span>
                          {row.client_name && row.consumer && (
                            <span className="ml-1.5 font-mono text-[10px] text-muted-foreground">{row.consumer}</span>
                          )}
                        </TableCell>
                        <TableCell className="whitespace-nowrap">
                          {row.platform}{row.model ? ` / ${row.model}` : ''}
                        </TableCell>
                        <TableCell>
                          <Badge variant={row.status === 'done' ? 'success' : row.status === 'error' ? 'destructive' : 'secondary'}>
                            {row.status}
                          </Badge>
                        </TableCell>
                        <TableCell className="hidden max-w-[320px] w-[320px] truncate lg:table-cell">
                          {row.error ? (
                            <button type="button" className="block w-full truncate text-left text-xs text-destructive hover:underline"
                              title={row.error}
                              onClick={() => setExpanded(expanded === row.task_id ? null : row.task_id)}>
                              {row.error}
                            </button>
                          ) : <span className="text-xs text-muted-foreground">—</span>}
                        </TableCell>
                        <TableCell className="whitespace-nowrap text-right text-muted-foreground tabular-nums">
                          {row.duration_ms ? `${(row.duration_ms / 1000).toFixed(1)}s` : '—'}
                        </TableCell>
                      </TableRow>
                      {expanded === row.task_id && row.error && (
                        <TableRow key={`${row.task_id}-detail`}>
                          <TableCell colSpan={6} className="bg-muted/40">
                            <div className="space-y-1.5 py-1">
                              <p className="whitespace-pre-wrap break-all text-xs text-destructive">{row.error}</p>
                              {row.url && <p className="break-all font-mono text-[11px] text-muted-foreground">{row.url}</p>}
                              <Button variant="outline" size="sm" className="gap-1" onClick={() => copyErr(row.error || '')}>
                                <Copy className="h-3 w-3" /> {t('tasks.copyErr')}
                              </Button>
                            </div>
                          </TableCell>
                        </TableRow>
                      )}
                    </>
                  ))}
                </TableBody>
              </Table>
              </div>

              {errCount === 0 && !hasFilter && !loadErr && (
                <p className="mt-3 text-xs text-muted-foreground">{t('tasks.noErrors')}</p>
              )}

              <Pagination
                page={data?.page ?? page}
                pages={data?.pages ?? 1}
                pageSize={data?.page_size ?? pageSize}
                total={data?.total ?? 0}
                onPage={setPage}
                onPageSize={(n) => { setPageSize(n); setPage(1) }}
              />
            </>
          )}
        </CardContent>
      </Card>

      <ClearTasksDialog
        open={clearOpen}
        onOpenChange={setClearOpen}
        mode={clearMode}
        onMode={(m) => { setClearMode(m); setClearPreview(null) }}
        beforeDate={clearBeforeDate}
        onBeforeDate={(v) => { setClearBeforeDate(v); setClearPreview(null) }}
        confirm={clearConfirm}
        onConfirm={setClearConfirm}
        preview={clearPreview}
        err={clearErr}
        busy={clearBusy}
        filteredTotal={data ? data.total : null}
        onPreview={loadClearPreview}
        onClear={doClear}
      />
    </div>
  )
}
