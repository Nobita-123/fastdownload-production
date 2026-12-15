import { useCallback, useEffect, useRef, useState } from 'react'
import { ClipboardPaste, Download, ExternalLink, PlaySquare, FileAudio, FileDown, Gauge, History, Link2, Loader2, Moon, Music, RotateCcw, Search, Sun, Trash2, X, Zap } from 'lucide-react'

type Job = {
  id: string; url: string; filename: string | null; mode: string; audio_format: string | null
  connections: number; status: string; bytes_downloaded: number; total_bytes: number | null
  percent: number | null; speed: number; eta: number | null; error: string | null
  content_type: string | null; file_available: boolean; created_at: string; completed_at: string | null
}
type Info = { filename: string; size: number | null; content_type: string; range_support: boolean; host: string; final_url: string }
type YtInfo = { video_id: string; title: string | null; author_name: string | null; author_url: string | null
  thumbnail_url: string | null; canonical_url: string; embed_url: string; provider: string
  download_supported: boolean; authorized_download_note: string; studio_url: string }
const isYouTubeUrl = (v: string) => { try { return /(^|\.)(youtube\.com|youtube-nocookie\.com|youtu\.be)$/.test(new URL(v).hostname) } catch { return false } }

const fmtBytes = (n: number | null | undefined) => {
  if (n == null) return 'Unknown size'
  const u = ['B', 'KB', 'MB', 'GB']; let i = 0; let v = n
  while (v >= 1024 && i < u.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(i ? 1 : 0)} ${u[i]}`
}
const fmtEta = (s: number | null) => s == null ? '' : s < 60 ? `${Math.ceil(s)}s left` : `${Math.floor(s / 60)}m ${Math.ceil(s % 60)}s left`
const ACTIVE = ['queued', 'downloading', 'converting']

async function api<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(path, { headers: { 'Content-Type': 'application/json' }, ...init })
  const data = await r.json().catch(() => ({}))
  if (!r.ok) {
    const d = (data as { detail?: unknown }).detail
    throw new Error(typeof d === 'string' ? d : (d as { message?: string })?.message || `Request failed (${r.status})`)
  }
  return data as T
}

export default function App() {
  const [theme, setTheme] = useState(() => localStorage.getItem('fd-theme') || 'dark')
  const [url, setUrl] = useState('')
  const [info, setInfo] = useState<Info | null>(null)
  const [yt, setYt] = useState<YtInfo | null>(null)
  const [mode, setMode] = useState<'original' | 'audio'>('original')
  const [audioFormat, setAudioFormat] = useState('mp3')
  const [connections, setConnections] = useState(4)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [notice, setNotice] = useState('')
  const [jobs, setJobs] = useState<Job[]>([])
  const sources = useRef<Map<string, EventSource>>(new Map())

  useEffect(() => {
    document.documentElement.dataset.theme = theme
    localStorage.setItem('fd-theme', theme)
  }, [theme])

  const upsert = useCallback((job: Job) => {
    setJobs(prev => {
      const i = prev.findIndex(j => j.id === job.id)
      if (i === -1) return [job, ...prev]
      const next = [...prev]; next[i] = job; return next
    })
  }, [])

  const watch = useCallback((id: string) => {
    if (sources.current.has(id)) return
    const es = new EventSource(`/api/download/${id}/events`)
    sources.current.set(id, es)
    es.onmessage = e => {
      const job = JSON.parse(e.data) as Job
      upsert(job)
      if (!ACTIVE.includes(job.status)) { es.close(); sources.current.delete(id) }
    }
    es.onerror = () => { // fallback: one poll, then let refresh/history catch up
      es.close(); sources.current.delete(id)
      api<Job>(`/api/download/${id}`).then(j => { upsert(j); if (ACTIVE.includes(j.status)) setTimeout(() => watch(id), 2000) }).catch(() => {})
    }
  }, [upsert])

  const loadHistory = useCallback(async () => {
    try {
      const list = await api<Job[]>('/api/history')
      setJobs(list)
      list.filter(j => ACTIVE.includes(j.status)).forEach(j => watch(j.id))
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not load history. Is the backend running?') }
  }, [watch])

  useEffect(() => { loadHistory() }, [loadHistory])

  const validate = (v: string) => {
    try {
      const u = new URL(v)
      if (!['http:', 'https:'].includes(u.protocol)) return 'Only http:// and https:// direct file links work.'
      if (/(^|\.)googlevideo\.com$/.test(u.hostname))
        return 'That is a raw stream link, not a direct file link.'
      return ''
    } catch { return 'That does not look like a valid URL.' }
  }

  const checkInfo = async () => {
    const v = validate(url.trim())
    if (v) { setError(v); return }
    setBusy(true); setError(''); setNotice(''); setInfo(null); setYt(null)
    try {
      if (isYouTubeUrl(url.trim())) setYt(await api<YtInfo>('/api/youtube/info', { method: 'POST', body: JSON.stringify({ url: url.trim() }) }))
      else setInfo(await api<Info>('/api/file/info', { method: 'POST', body: JSON.stringify({ url: url.trim() }) }))
    }
    catch (e) { setError(e instanceof Error ? e.message : 'Could not fetch info.') }
    finally { setBusy(false) }
  }

  const startDownload = async () => {
    if (isYouTubeUrl(url.trim())) { setError('YouTube downloading is not supported. Use Check to view video info, or paste a direct file link.'); return }
    const v = validate(url.trim())
    if (v) { setError(v); return }
    setBusy(true); setError('')
    try {
      const job = await api<Job>('/api/download', {
        method: 'POST',
        body: JSON.stringify({ url: url.trim(), mode, audio_format: mode === 'audio' ? audioFormat : null, connections }),
      })
      upsert(job); watch(job.id); setNotice('Download started.')
    } catch (e) { setError(e instanceof Error ? e.message : 'Could not start download.') }
    finally { setBusy(false) }
  }

  const paste = async () => {
    try { const t = await navigator.clipboard.readText(); if (t) { setUrl(t.trim()); setError('') } }
    catch { setError('Clipboard access was blocked by the browser. Paste with Ctrl+V instead.') }
  }

  const act = async (path: string, method = 'POST') => {
    try { await api(path, { method }); await loadHistory() }
    catch (e) { setError(e instanceof Error ? e.message : 'Action failed.') }
  }

  const active = jobs.filter(j => ACTIVE.includes(j.status))
  const history = jobs.filter(j => !ACTIVE.includes(j.status))

  const jobCard = (j: Job) => (
    <article className="card job" key={j.id}>
      <div className="job-head">
        {j.mode === 'audio' ? <FileAudio aria-hidden /> : <FileDown aria-hidden />}
        <div className="job-title">
          <strong>{j.filename || j.url}</strong>
          <span>{j.mode === 'audio' ? `Audio · ${(j.audio_format || '').toUpperCase()}` : 'Original file'} · {j.connections} connections · {new Date(j.created_at).toLocaleString()}</span>
        </div>
        <span className={`badge ${j.status}`}>{j.status}</span>
      </div>
      {ACTIVE.includes(j.status) && (
        <>
          <div className="bar" role="progressbar" aria-valuenow={j.percent ?? undefined} aria-valuemin={0} aria-valuemax={100} aria-label="Download progress">
            <div style={{ width: `${j.percent ?? 0}%` }} className={j.percent == null ? 'indeterminate' : ''} />
          </div>
          <p className="meta">
            {j.status === 'converting' ? 'Converting audio with FFmpeg…'
              : j.status === 'queued' ? 'Waiting in queue…'
              : `${fmtBytes(j.bytes_downloaded)} / ${fmtBytes(j.total_bytes)}${j.percent != null ? ` · ${j.percent}%` : ''} · ${fmtBytes(j.speed)}/s ${fmtEta(j.eta)}`}
          </p>
        </>
      )}
      {j.status === 'completed' && <p className="meta">{fmtBytes(j.total_bytes)} · ready</p>}
      {j.error && <p className="err-text">{j.error}</p>}
      <div className="row">
        {j.status === 'completed' && j.file_available && (
          <a className="btn primary" href={`/api/download/${j.id}/file`} download><Download size={16} /> Download file</a>
        )}
        {ACTIVE.includes(j.status) && <button className="btn danger" onClick={() => act(`/api/download/${j.id}/cancel`)}><X size={16} /> Cancel</button>}
        {(j.status === 'failed' || j.status === 'cancelled') && (
          <button className="btn" onClick={async () => { await act(`/api/download/${j.id}/retry`); watch(j.id) }}><RotateCcw size={16} /> Retry</button>
        )}
        {!ACTIVE.includes(j.status) && <button className="btn ghost" aria-label="Delete history record" onClick={() => act(`/api/history/${j.id}`, 'DELETE')}><Trash2 size={16} /> Delete</button>}
      </div>
    </article>
  )

  return (
    <div className="wrap">
      <header>
        <div className="brand"><span className="logo"><Zap /></span><div><h1>FastDownload</h1><p>Direct-link media downloader</p></div></div>
        <button className="btn ghost" aria-label="Toggle theme" onClick={() => setTheme(theme === 'dark' ? 'light' : 'dark')}>
          {theme === 'dark' ? <Sun size={18} /> : <Moon size={18} />}
        </button>
      </header>

      <section className="hero card">
        <h2>Paste a direct file link. Get the file — fast.</h2>
        <p>Multi-connection downloads for direct http/https links to files you own or have the right to download. Paste a YouTube link to view its official info and embedded player — YouTube downloading itself is not supported.</p>
        <label className="sr" htmlFor="url">Direct file URL</label>
        <div className="url-row">
          <Link2 aria-hidden />
          <input id="url" type="url" placeholder="https://example.com/video.mp4  or  https://youtube.com/watch?v=..." value={url}
            onChange={e => { setUrl(e.target.value); setInfo(null); setYt(null) }}
            onKeyDown={e => { if (e.key === 'Enter' && !busy) checkInfo() }} />
          <button className="btn ghost" onClick={paste} aria-label="Paste from clipboard"><ClipboardPaste size={16} /> Paste</button>
          {url && <button className="btn ghost" aria-label="Clear input" onClick={() => { setUrl(''); setInfo(null); setYt(null); setError('') }}><X size={16} /></button>}
          <button className="btn primary" disabled={busy || !url.trim()} onClick={checkInfo}>
            {busy ? <Loader2 className="spin" size={16} /> : <Search size={16} />} Check
          </button>
        </div>
        {error && <p className="alert error" role="alert">{error}</p>}
        {notice && <p className="alert ok" role="status">{notice}</p>}

        {info && (
          <div className="info">
            <div><strong>{info.filename}</strong><span>{fmtBytes(info.size)} · {info.content_type} · host {info.host} · {info.range_support ? 'Range supported (fast multi-connection)' : 'No Range support (single stream)'}</span></div>
            {(info.content_type?.startsWith('video/') || /\.(mp4|webm|mov|m4v)(\?|#|$)/i.test(info.final_url)) && (
              <div className="browser-player">
                <video src={info.final_url} controls playsInline preload="metadata" />
                <span>Browser player — plays the direct file link here, no download needed. If the host blocks streaming, use Start download below.</span>
              </div>
            )}
            {(info.content_type?.startsWith('audio/') || /\.(mp3|m4a|opus|ogg|wav)(\?|#|$)/i.test(info.final_url)) && (
              <div className="browser-player">
                <audio src={info.final_url} controls preload="metadata" />
                <span>Browser player — plays the direct audio link here, no download needed.</span>
              </div>
            )}
          </div>
        )}

        {yt && (
          <div className="yt-card">
            <div className="yt-head">
              {yt.thumbnail_url && <img src={yt.thumbnail_url} alt="" className="yt-thumb" />}
              <div>
                <strong>{yt.title || 'YouTube video'}</strong>
                <span>{yt.author_url
                  ? <a href={yt.author_url} target="_blank" rel="noreferrer">{yt.author_name}</a>
                  : yt.author_name} · {yt.provider} · ID {yt.video_id}</span>
              </div>
            </div>
            <div className="yt-player">
              <iframe src={yt.embed_url} title={yt.title || 'YouTube video'} loading="lazy"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture"
                allowFullScreen referrerPolicy="strict-origin-when-cross-origin" />
            </div>
            <div className="row">
              <a className="btn primary" href={yt.canonical_url} target="_blank" rel="noreferrer"><PlaySquare size={16} /> Open on YouTube</a>
              <a className="btn" href={yt.studio_url} target="_blank" rel="noreferrer"><ExternalLink size={16} /> Download my own video via YouTube Studio</a>
            </div>
            <p className="alert error" role="note">{yt.authorized_download_note}</p>
          </div>
        )}

        {!yt && <div className="controls">
          <div className="segmented" role="group" aria-label="Download mode">
            <button className={mode === 'original' ? 'on' : ''} onClick={() => setMode('original')}><FileDown size={16} /> Original</button>
            <button className={mode === 'audio' ? 'on' : ''} onClick={() => setMode('audio')}><Music size={16} /> Audio only</button>
          </div>
          {mode === 'audio' && (
            <label>Format
              <select value={audioFormat} onChange={e => setAudioFormat(e.target.value)} aria-label="Audio format">
                <option value="mp3">MP3 · 192 kbps</option><option value="m4a">M4A · 192 kbps</option><option value="opus">Opus · 128 kbps</option>
              </select>
            </label>
          )}
          <label className="slider"><Gauge size={16} /> Connections: {connections}
            <input type="range" min={1} max={16} value={connections} onChange={e => setConnections(+e.target.value)} aria-label="Parallel connections" />
          </label>
          <button className="btn primary big" disabled={busy || !url.trim()} onClick={startDownload}>
            {busy ? <Loader2 className="spin" size={18} /> : <Download size={18} />} Start download
          </button>
        </div>}
      </section>

      <section aria-label="Active downloads">
        <h3>Download manager</h3>
        {active.length === 0 ? <p className="empty card">No active downloads. Paste a direct link above to start one.</p> : active.map(jobCard)}
      </section>

      <section aria-label="Download history">
        <div className="section-head"><h3><History size={18} /> Recent downloads</h3>
          {history.length > 0 && <button className="btn ghost" onClick={() => act('/api/history', 'DELETE')}><Trash2 size={16} /> Clear history</button>}
        </div>
        {history.length === 0 ? <p className="empty card">Nothing here yet — completed, failed, and cancelled downloads will appear here and survive refreshes.</p> : history.map(jobCard)}
      </section>
      <footer>Only download content you own or are authorized to download.</footer>
    </div>
  )
}
