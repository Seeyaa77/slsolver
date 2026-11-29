import React, { useState, useEffect, useRef, useCallback } from 'react'

// Backend origin. Empty string = same origin (local Flask serving the build).
const API = import.meta.env.VITE_API_BASE ?? ''
import { motion, AnimatePresence } from 'motion/react'
import {
  Link as LinkIcon,
  ArrowRight,
  Check,
  Copy,
  Download,
  WarningCircle,
  CircleNotch,
  ClockCounterClockwise,
  X,
  SealCheck,
  Sun,
  Moon,
  Palette,
  SealQuestion
} from '@phosphor-icons/react'

// --- constants ---------------------------------------------------
const STAGES = [
  'membuka shortlink',
  'replay api (session → verify → go)',
  'mengikuti halaman hop',
  'resolve tautan akhir'
]
const THEMES = ['espresso', 'cocoa', 'latte'] // dark, dark-alt, light

// --- helpers -----------------------------------------------------
function fmtBytes(n) {
  if (!n) return '—'
  if (n < 1024) return n + ' B'
  if (n < 1024 * 1024) return (n / 1024).toFixed(1) + ' KB'
  if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(2) + ' MB'
  return (n / 1024 / 1024 / 1024).toFixed(2) + ' GB'
}
function relTime(ts) {
  const s = Math.floor((Date.now() - ts) / 1000)
  if (s < 60) return s + ' detik lalu'
  if (s < 3600) return Math.floor(s / 60) + ' menit lalu'
  if (s < 86400) return Math.floor(s / 3600) + ' jam lalu'
  return Math.floor(s / 86400) + ' hari lalu'
}
function copyText(t, setToast) {
  navigator.clipboard.writeText(t).then(() => setToast('Tersalin'))
}
function openUrl(u) { window.open(u, '_blank', 'noopener,noreferrer') }

// --- components --------------------------------------------------
function StatusDot({state}) {
  const base = {width: 10, height: 10, borderRadius: '9999px', flexShrink: 0}
  const pulse = {scale: [1, 1.1, 1], transition: {repeat: Infinity, duration: 1}}
  if (state === 'running') return <motion.div style={{...base, background: 'var(--accent)'}} animate={pulse} />
  if (state === 'done') return <div style={{...base, background: 'var(--ok)'}} />
  if (state === 'error') return <div style={{...base, background: 'var(--err)'}} />
  return <div style={{...base, background: 'var(--line)'}} />
}

function Toast() {
  const [msg, setMsg] = useState('')
  useEffect(() => { if (msg) { const t = setTimeout(() => setMsg(''), 1800); return () => clearTimeout(t) } }, [msg])
  if (!msg) return null
  return <motion.div initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} exit={{opacity: 0}} style={styles.toast}>{msg}</motion.div>
}

function ThemeSwitch({theme, setTheme}) {
  return (
    <select value={theme} onChange={e => setTheme(e.target.value)} style={styles.themeSelect}>
      {THEMES.map(t => <option key={t} value={t}>{t.charAt(0).toUpperCase() + t.slice(1)}</option>)}</select>
  )
}

function InputCard({value, onChange, onSubmit, disabled, direct, setDirect, support}) {
  return (
    <form onSubmit={onSubmit} style={styles.form}>
      <label style={styles.label}>Link safelink</label>
      <div style={styles.inputRow}>
        <input
          type="text"
          value={value}
          onChange={onChange}
          disabled={disabled}
          placeholder="https://sfl.gl/... atau https://move2link.co/..."
          style={styles.input}
          autoComplete="off"
        />
        <button type="submit" disabled={disabled || !value.trim()} style={styles.btnPrimary}>
          <ArrowRight size={18} weight="fill" />
        </button>
      </div>
      <label style={styles.directLabel}>
        <input type="checkbox" checked={direct} onChange={e => setDirect(e.target.checked)} disabled={disabled} />
        <span>Ambil tautan unduhan langsung (MediaFire)</span>
      </label>
      {support.length > 0 && (
        <div style={styles.supportRow}>
          <span style={styles.supportLabel}>Didukung</span>
          {support.map(s => {
            const on = s.match.some(m => value.toLowerCase().includes(m))
            return (
              <span key={s.host} title={s.note} style={on ? {...styles.chip, ...styles.chipOn} : styles.chip}>
                {s.host}
              </span>
            )
          })}
        </div>
      )}
    </form>
  )
}

function LogLine({line, index}) {
  const isStage = line.type === 'stage'
  const isOk = line.type === 'ok'
  const isInfo = line.type === 'info'
  const isBad = line.type === 'bad'
  const icon = isStage ? <span style={styles.stageChip}>{line.n}/{line.total}</span> :
               isOk ? <Check size={14} weight="bold" style={styles.okIcon} /> :
               isInfo ? <LinkIcon size={14} style={styles.infoIcon} /> :
               isBad ? <WarningCircle size={14} style={styles.badIcon} /> : null
  return (
    <motion.div key={index} initial={{opacity: 0, x: -10}} animate={{opacity: 1, x: 0}} style={styles.logLine}>
      <div style={styles.logIcon}>{icon}</div>
      <div style={isStage ? styles.stageText : (isBad ? styles.badText : styles.logText)}>
        {isStage ? line.text : line.text}
      </div>
    </motion.div>
  )
}

function ApiCalls({calls}) {
  if (!calls || !calls.length) return null
  return (
    <motion.div initial={{opacity: 0, height: 0}} animate={{opacity: 1, height: 'auto'}} style={styles.apiBox}>
      <div style={styles.apiHead}>Panggilan API</div>
      {calls.map(([name, status, note], i) => (
        <div key={i} style={styles.apiRow}>
          <span style={{...styles.apiName, width: 90}}>{name}</span>
          <span style={{...styles.apiStatus, color: status >= 200 && status < 300 ? 'var(--ok)' : 'var(--err)'}}>{status}</span>
          <span style={styles.apiNote}>{note}</span>
        </div>
      ))}
    </motion.div>
  )
}

function ResultCard({result, onCopy, onOpen}) {
  if (!result) return null
  const {final, direct, chain} = result
  const host = final ? new URL(final).hostname : '—'
  const hasDirect = direct && !direct.error
  return (
    <motion.section initial={{opacity: 0, y: 20}} animate={{opacity: 1, y: 0}} style={styles.resultCard}>
      <div style={styles.resHead}>
        <SealCheck size={20} style={{color: 'var(--ok)'}} />
        <span>Hasil</span>
      </div>
      <div style={styles.resRow}>
        <span style={styles.resLabel}>Destinasi</span>
        <a href={final} target="_blank" rel="noopener noreferrer" style={styles.resUrl}>{final}</a>
      </div>
      <div style={styles.resRow}>
        <span style={styles.resLabel}>Host</span>
        <span style={styles.resVal}>{host}</span>
      </div>
      {result.provider && (
        <div style={styles.resRow}>
          <span style={styles.resLabel}>Provider</span>
          <span style={styles.resVal}>{result.provider.name} · {result.provider.kind}</span>
        </div>
      )}
      {result.elapsed != null && (
        <div style={styles.resRow}>
          <span style={styles.resLabel}>Waktu</span>
          <span style={styles.resVal}>{result.elapsed}s</span>
        </div>
      )}
      {hasDirect && (
        <>
          <div style={styles.resRow}>
            <span style={styles.resLabel}>Direct link</span>
            <div style={styles.directRow}>
              <a href={direct.direct} target="_blank" rel="noopener noreferrer" style={styles.resUrl}>{direct.direct}</a>
              <button onClick={() => onCopy(direct.direct)} style={styles.btnGhost} title="Salin">
                <Copy size={14} weight="regular" />
              </button>
              <button onClick={() => onOpen(direct.direct)} style={styles.btnGhost} title="Buka">
                <ArrowRight size={14} weight="regular" />
              </button>
            </div>
          </div>
          <div style={styles.resRow}>
            <span style={styles.resLabel}>Info</span>
            <span style={styles.resVal}>
              {direct.status} · {direct.type} · {fmtBytes(direct.size)} · {direct.filename}
            </span>
          </div>
        </>
      )}
      {!hasDirect && direct && (
        <div style={styles.resRow}>
          <span style={styles.resLabel}>Direct</span>
          <span style={{color: 'var(--err)'}}>Gagal: {direct.error}</span>
        </div>
      )}
    </motion.section>
  )
}

function HistoryList({items, onSelect, onClear}) {
  if (!items.length) return null
  return (
    <motion.section initial={{opacity: 0}} animate={{opacity: 1}} style={styles.historyCard}>
      <div style={{...styles.resHead, justifyContent: 'space-between'}}>
        <span><SealQuestion size={20} style={{color: 'var(--muted)'}} /> Riwayat</span>
        {items.length > 1 && <button onClick={onClear} style={styles.btnGhostSmall}>Bersihkan</button>}
      </div>
      <ul style={styles.historyList}>
        {items.map(it => (
          <li key={it.id} onClick={() => onSelect(it)} style={styles.historyItem}>
            <div style={styles.histMain}>
              <span style={styles.histUrl}>{it.final}</span>
              <span style={styles.histMeta}>{it.host} · {fmtBytes(it.size)} · {relTime(it.at)}</span>
            </div>
          </li>
        ))}
      </ul>
    </motion.section>
  )
}

// --- App ---------------------------------------------------------
export default function App() {
  const [url, setUrl] = useState('')
  const [running, setRunning] = useState(false)
  const [log, setLog] = useState([])
  const [calls, setCalls] = useState([])
  const [result, setResult] = useState(null)
  const [error, setError] = useState(null)
  const [elapsed, setElapsed] = useState(0)
  const [theme, setTheme] = useState(() => localStorage.getItem('sls-theme') || 'espresso')
  const [history, setHistory] = useState(() => JSON.parse(localStorage.getItem('sls-hist') || '[]'))
  const [direct, setDirect] = useState(false)
  const [support, setSupport] = useState([])
  const [toast, setToast] = useState('')
  const esRef = useRef(null)
  const timerRef = useRef(null)

  useEffect(() => {
    document.documentElement.setAttribute('data-theme', theme)
    localStorage.setItem('sls-theme', theme)
  }, [theme])

  useEffect(() => {
    fetch(API + '/api/support')
      .then(r => r.json())
      .then(d => { if (Array.isArray(d)) setSupport(d) })
      .catch(() => {})
  }, [])

  function startTimer() {
    const t0 = Date.now()
    timerRef.current = setInterval(() => setElapsed(Date.now() - t0), 100)
  }
  function stopTimer() { if (timerRef.current) { clearInterval(timerRef.current); timerRef.current = null } }

  function handleSubmit(e) {
    e.preventDefault()
    if (!url.trim() || running) return
    setRunning(true)
    setLog([])
    setCalls([])
    setResult(null)
    setError(null)
    setElapsed(0)
    startTimer()

    // /api/solve blocks until the browser finishes, so progress is read from a
    // separate endpoint while the request is in flight.
    const job = (crypto.randomUUID ? crypto.randomUUID() : String(Date.now())).replace(/-/g, '')
    let seen = 0
    const poll = setInterval(() => {
      fetch(`${API}/api/progress/${job}`)
        .then(r => r.json())
        .then(d => {
          const evs = d.events || []
          if (evs.length <= seen) return
          const fresh = evs.slice(seen).filter(m => ['stage', 'ok', 'info', 'bad'].includes(m.type))
          seen = evs.length
          if (fresh.length) setLog(l => [...l, ...fresh])
        })
        .catch(() => {})
    }, 350)
    esRef.current = {close: () => clearInterval(poll)}

    fetch(API + '/api/solve', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({url, job, direct})})
      .then(r => r.json())
      .then(r => {
        clearInterval(poll)
        if (r.error) throw new Error(r.error === 'busy' ? 'Masih ada proses lain, tunggu sebentar' : r.error)
        setResult(r)
        setCalls((r.chain || []).find(c => c.step === 'api')?.calls || [])
        stopTimer()
        setRunning(false)
        const entry = {
          id: Date.now(),
          url,
          final: r.final,
          direct: r.direct,
          host: r.final ? new URL(r.final).hostname : '',
          size: r.direct?.size ?? 0,
          at: Date.now()
        }
        const next = [entry, ...history.slice(0, 5)]
        setHistory(next)
        localStorage.setItem('sls-hist', JSON.stringify(next))
      })
      .catch(err => { clearInterval(poll); setError(err.message); stopTimer(); setRunning(false) })
  }

  function selectHist(item) {
    setResult({final: item.final, direct: item.direct, chain: []})
  }
  function clearHist() { setHistory([]); localStorage.setItem('sls-hist', '[]') }

  // derive current stage index from last 'stage' log
  const stageIdx = log.findLastIndex(l => l.type === 'stage')
  const currentStage = stageIdx >= 0 ? log[stageIdx].n - 1 : -1

  return (
    <div style={styles.app}>
      {/* noise overlay */}
      <div style={styles.noise} aria-hidden="true" />

      <header style={styles.header}>
        <div style={styles.brand}>
          <div style={styles.wordmark}>slsolver</div>
          <div style={styles.tagline}>made by lieyrism</div>
        </div>
        <div style={styles.headerRight}>
          <ThemeSwitch theme={theme} setTheme={setTheme} />
          <StatusDot state={running ? 'running' : (error ? 'error' : (result ? 'done' : 'idle'))} />
        </div>
      </header>

      <main style={styles.main}>
        <InputCard value={url} onChange={e => setUrl(e.target.value)} onSubmit={handleSubmit} disabled={running} direct={direct} setDirect={setDirect} support={support} />

        {running && (
          <motion.div initial={{opacity: 0}} animate={{opacity: 1}} style={styles.progressCard}>
            <div style={styles.progHead}>
              <span>Progres</span>
              <span style={styles.timer}>{(elapsed/1000).toFixed(1)}s</span>
            </div>
            <div style={styles.logBox}>
              {log.map((l, i) => <LogLine key={i} line={l} index={i} />)}
            </div>
            <ApiCalls calls={calls} />
          </motion.div>
        )}

        {error && (
          <motion.section initial={{opacity: 0, y: 10}} animate={{opacity: 1, y: 0}} style={{...styles.resultCard, borderColor: 'var(--err)'}}>
            <div style={{...styles.resHead, color: 'var(--err)'}}><WarningCircle size={20} /> Kesalahan</div>
            <pre style={styles.errText}>{error}</pre>
          </motion.section>
        )}

        {result && <ResultCard result={result} onCopy={copyText} onOpen={openUrl} />}

        {!running && !result && !error && history.length === 0 && (
          <motion.p initial={{opacity: 0}} animate={{opacity: 1}} style={styles.emptyHint}>
            Belum ada hasil. Tempel link safelink di atas, tekan Solve.
          </motion.p>
        )}

        <HistoryList items={history} onSelect={selectHist} onClear={clearHist} />
      </main>

      <Toast />
    </div>
  )
}

// --- styles object -----------------------------------------------
const styles = {
  app: {
    minHeight: '100vh',
    background: 'var(--bg)',
    color: 'var(--text)',
    fontFamily: '"Geist", system-ui, sans-serif',
    position: 'relative'
  },
  noise: {
    position: 'fixed', inset: 0, pointerEvents: 'none', opacity: 0.025,
    backgroundImage: `url("data:image/svg+xml,%3Csvg viewBox='0 0 256 256' xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='0.9' numOctaves='4' stitchTiles='stitch'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E")`,
    zIndex: 0
  },
  header: {
    display: 'flex', alignItems: 'center', justifyContent: 'space-between',
    padding: '18px 24px', borderBottom: '1px solid var(--line)',
    position: 'sticky', top: 0, background: 'var(--bg)', zIndex: 10
  },
  brand: {display: 'flex', flexDirection: 'column', gap: 2},
  wordmark: {fontSize: 22, fontWeight: 600, letterSpacing: -0.5, color: 'var(--text)'},
  tagline: {fontSize: 11, fontWeight: 500, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: 0.08, fontFamily: '"Geist Mono", monospace'},
  headerRight: {display: 'flex', alignItems: 'center', gap: 12},
  themeSelect: {
    background: 'var(--panel)', border: '1px solid var(--line)', color: 'var(--text)',
    padding: '6px 10px', borderRadius: 'var(--r-sm)', fontSize: 12,
    fontFamily: '"Geist Mono", monospace', outline: 'none', cursor: 'pointer'
  },
  form: {display: 'flex', flexDirection: 'column', gap: 8},
  label: {fontSize: 13, fontWeight: 500, color: 'var(--muted)'},
  inputRow: {display: 'flex', gap: 10},
  directLabel: {display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, fontSize: 13, color: 'var(--muted)', cursor: 'pointer', userSelect: 'none'},
  supportRow: {display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap', marginTop: 4},
  supportLabel: {fontSize: 11, fontWeight: 600, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: 0.08, fontFamily: '"Geist Mono", monospace', marginRight: 2},
  chip: {fontSize: 11, fontFamily: '"Geist Mono", monospace', color: 'var(--dim)', border: '1px solid var(--line-2)', borderRadius: '9999px', padding: '3px 9px'},
  chipOn: {color: 'var(--accent-ink)', background: 'var(--accent)', borderColor: 'var(--accent)'},
  input: {
    flex: 1, background: 'var(--panel-2)', border: '1px solid var(--line-2)',
    color: 'var(--text)', padding: '12px 14px', borderRadius: 'var(--r-sm)',
    fontSize: 15, fontFamily: '"Geist Mono", monospace', outline: 'none',
    transition: 'border-color .15s, box-shadow .15s'
  },
  btnPrimary: {
    background: 'var(--accent)', color: 'var(--accent-ink)', border: 'none',
    padding: '0 20px', borderRadius: 'var(--r-sm)', fontSize: 15, fontWeight: 600,
    cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center',
    transition: 'filter .15s, transform .05s'
  },
  main: {maxWidth: 860, margin: '0 auto', padding: '28px 20px 60px', position: 'relative', zIndex: 1},
  progressCard: {background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 'var(--r)', padding: '18px', marginTop: '20px'},
  progHead: {display: 'flex', justifyContent: 'space-between', marginBottom: 12, fontSize: 14, fontWeight: 500},
  timer: {fontFamily: '"Geist Mono", monospace', color: 'var(--muted)'},
  logBox: {display: 'flex', flexDirection: 'column', gap: 6},
  logLine: {display: 'flex', alignItems: 'center', gap: 10, fontSize: 13},
  logIcon: {width: 24, textAlign: 'center'},
  logText: {color: 'var(--text)', fontFamily: '"Geist Mono", monospace'},
  stageText: {color: 'var(--text)', fontWeight: 500},
  stageChip: {fontSize: 11, fontWeight: 600, color: 'var(--accent-ink)', background: 'var(--accent)', padding: '2px 6px', borderRadius: '9999px', fontFamily: '"Geist Mono", monospace'},
  okIcon: {color: 'var(--ok)'},
  infoIcon: {color: 'var(--accent)'},
  badIcon: {color: 'var(--err)'},
  badText: {color: 'var(--err)', fontFamily: '"Geist Mono", monospace'},
  apiBox: {marginTop: 14, padding: '12px', background: 'var(--panel-2)', border: '1px solid var(--line-2)', borderRadius: 'var(--r-sm)'},
  apiHead: {fontSize: 12, fontWeight: 600, color: 'var(--muted)', marginBottom: 8, textTransform: 'uppercase', letterSpacing: 0.08},
  apiRow: {display: 'flex', gap: 12, fontSize: 12, fontFamily: '"Geist Mono", monospace', padding: '4px 0'},
  apiName: {color: 'var(--muted)'},
  apiStatus: {fontWeight: 600, minWidth: 40},
  apiNote: {color: 'var(--dim)', flex: 1, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'},
  resultCard: {background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 'var(--r)', padding: '20px', marginTop: '20px'},
  resHead: {display: 'flex', alignItems: 'center', gap: 8, fontSize: 16, fontWeight: 600, marginBottom: 14},
  resRow: {display: 'flex', flexDirection: 'column', gap: 4, marginBottom: 12},
  resLabel: {fontSize: 11, fontWeight: 600, color: 'var(--muted)', textTransform: 'uppercase', letterSpacing: 0.08},
  resUrl: {fontSize: 13, color: 'var(--accent)', wordBreak: 'break-all', textDecoration: 'none', fontFamily: '"Geist Mono", monospace'},
  resVal: {fontSize: 13, color: 'var(--text)', fontFamily: '"Geist Mono", monospace'},
  directRow: {display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap'},
  btnGhost: {background: 'transparent', border: '1px solid var(--line-2)', color: 'var(--muted)', padding: '6px 10px', borderRadius: 'var(--r-sm)', cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', transition: 'background .15s, color .15s'},
  btnGhostSmall: {background: 'transparent', border: '1px solid var(--line-2)', color: 'var(--muted)', padding: '4px 8px', borderRadius: 'var(--r-sm)', cursor: 'pointer', fontSize: 11, fontFamily: '"Geist Mono", monospace', transition: 'background .15s, color .15s'},
  historyCard: {background: 'var(--panel)', border: '1px solid var(--line)', borderRadius: 'var(--r)', padding: '16px', marginTop: '20px'},
  historyList: {listStyle: 'none', padding: 0, margin: 0, display: 'flex', flexDirection: 'column', gap: 8},
  historyItem: {background: 'var(--panel-2)', border: '1px solid var(--line-2)', borderRadius: 'var(--r-sm)', padding: '10px 12px', cursor: 'pointer', transition: 'border-color .15s'},
  histMain: {display: 'flex', flexDirection: 'column', gap: 2},
  histUrl: {fontSize: 13, color: 'var(--accent)', wordBreak: 'break-all', fontFamily: '"Geist Mono", monospace'},
  histMeta: {fontSize: 11, color: 'var(--dim)', fontFamily: '"Geist Mono", monospace'},
  emptyHint: {textAlign: 'center', color: 'var(--dim)', fontSize: 14, marginTop: '40px'},
  errText: {fontSize: 13, color: 'var(--err)', background: 'var(--panel-2)', padding: '12px', borderRadius: 'var(--r-sm)', overflow: 'auto', fontFamily: '"Geist Mono", monospace'},
  toast: {position: 'fixed', bottom: 24, right: 24, background: 'var(--panel)', border: '1px solid var(--line)', color: 'var(--text)', padding: '10px 14px', borderRadius: 'var(--r-sm)', fontSize: 13, zIndex: 50, boxShadow: '0 8px 30px rgba(0,0,0,.4)'}
}

// inject :hover/:focus/:disabled via style tags (motion supports only inline)
if (typeof document !== 'undefined') {
  const style = document.createElement('style')
  style.textContent = `
    .btn-primary:hover { filter: brightness(1.08) }
    .btn-primary:active { transform: scale(0.98) }
    .btn-primary:disabled { opacity: 0.5; cursor: not-allowed }
    input[type=text]:focus { border-color: var(--focus); box-shadow: 0 0 0 3px color-mix(in srgb, var(--focus) 25%, transparent) }
    .btn-ghost:hover { background: var(--line-2); color: var(--text) }
    .btn-ghost-small:hover { background: var(--line-2); color: var(--text) }
    .history-item:hover { border-color: var(--accent) }
  `
  document.head.appendChild(style)
}
