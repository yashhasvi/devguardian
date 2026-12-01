if (typeof window !== "undefined" && !window.__devguardianFetchWithCredentials) {
    window.__devguardianFetchWithCredentials = true;
    const originalFetch = window.fetch.bind(window);
    window.fetch = (input, init = {}) =>
        originalFetch(input, { ...init, credentials: "include" });
}

import { useCallback, useEffect, useState } from 'react'
import {
  Activity, AlertCircle, ArrowUpRight, Bot, Check,
  CheckCircle2, ChevronRight, Circle, 
  Code2, FileCode2, GitBranch, LayoutDashboard,
  LoaderCircle, RefreshCw, ShieldCheck, Sparkles, Terminal,
  XCircle, Zap
} from 'lucide-react'

const API = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'
const REPO = 'yashhasvi/devguardian-demo'
const RUN_ID = '45779031691'
// The backend supplies the current failed demo run ID.

function StatCard({ icon: Icon, label, value, detail, tone = 'default' }) {
  const tones = {
    default: 'text-slate-300 bg-slate-800',
    green: 'text-emerald-400 bg-emerald-400/10',
    red: 'text-rose-400 bg-rose-400/10',
    purple: 'text-violet-400 bg-violet-400/10',
  }

  return (
    <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
      <div className="flex items-center justify-between">
        <span className="text-sm text-slate-400">{label}</span>
        <span className={`rounded-lg p-2 ${tones[tone]}`}>
          <Icon size={17} />
        </span>
      </div>
      <div className="mt-4 text-3xl font-semibold tracking-tight text-white">{value}</div>
      <p className="mt-1 text-xs text-slate-500">{detail}</p>
    </div>
  )
}

function SectionTitle({ icon: Icon, title, subtitle, action }) {
  return (
    <div className="mb-4 flex items-center justify-between gap-3">
      <div className="flex items-center gap-3">
        <div className="rounded-lg bg-slate-800 p-2 text-slate-300">
          <Icon size={17} />
        </div>
        <div>
          <h2 className="text-sm font-semibold text-white">{title}</h2>
          {subtitle && <p className="mt-0.5 text-xs text-slate-500">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  )
}

function StatusPill({ status }) {
  const recovered = status === 'recovered' || status === 'completed'
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium ${
      recovered
        ? 'border-emerald-500/20 bg-emerald-500/10 text-emerald-400'
        : 'border-amber-500/20 bg-amber-500/10 text-amber-400'
    }`}>
      {recovered ? <CheckCircle2 size={13} /> : <AlertCircle size={13} />}
      {status || 'Unknown'}
    </span>
  )
}

function Timeline({ events }) {
  if (!events?.length) {
    return <p className="text-sm text-slate-500">No timeline events available.</p>
  }

  const visibleEvents = events.some(event => event.step_key)
    ? Array.from(events.reduce((latest, event) => {
        latest.set(event.step_key || event.label, event)
        return latest
      }, new Map()).values())
    : events

  return (
    <div className="space-y-0">
      {visibleEvents.map((event, index) => {
        const done = event.status === 'completed'
        const running = event.status === 'running'

        return (
          <div className="relative flex gap-3 pb-5 last:pb-0" key={event.id ?? index}>
            {index !== events.length - 1 && (
              <div className="absolute left-[11px] top-6 h-full w-px bg-slate-800" />
            )}
            <div className={`relative z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${
              done ? 'bg-emerald-400/10 text-emerald-400'
                : running ? 'bg-amber-400/10 text-amber-400'
                  : 'bg-slate-800 text-slate-500'
            }`}>
              {done ? <Check size={13} /> : running ? <LoaderCircle size={13} /> : <Circle size={9} />}
            </div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <p className="text-sm font-medium text-slate-200">{event.label}</p>
                <span className="text-[11px] text-slate-500">{event.timestamp}</span>
              </div>
              <p className={`mt-1 text-xs capitalize ${
                done ? 'text-emerald-400' : running ? 'text-amber-400' : 'text-slate-500'
              }`}>{event.status}</p>
            </div>
          </div>
        )
      })}
    </div>
  )
}

function App() {
  const [data, setData] = useState(null)
  const [timeline, setTimeline] = useState([])
  const [report, setReport] = useState('')
  const [loading, setLoading] = useState(false)
  const [showDashboard, setShowDashboard] = useState(false)
  const [demoStarting, setDemoStarting] = useState(false)
  const [demoRunId, setDemoRunId] = useState(null)
  const demoBase = `${API}/api/github/${REPO}/runs/${demoRunId || RUN_ID}`
  const [error, setError] = useState('')
  const [lastUpdated, setLastUpdated] = useState(null)
  const [uploadFile, setUploadFile] = useState(null)
  const [uploading, setUploading] = useState(false)
  const [uploadResult, setUploadResult] = useState(null)
  const [uploadError, setUploadError] = useState('')
  const [projectMode, setProjectMode] = useState(false)
  const [activeProjectId, setActiveProjectId] = useState(null)
  const [projectAnalysis, setProjectAnalysis] = useState(null)
  const [analysisStarting, setAnalysisStarting] = useState(false)
  const [analysisError, setAnalysisError] = useState('')
  const [githubUser, setGithubUser] = useState(null)
  const [githubRepos, setGithubRepos] = useState([])
  const [selectedRepo, setSelectedRepo] = useState(null)
  const [githubLoading, setGithubLoading] = useState(false)
  const [githubError, setGithubError] = useState('')



  const connectGitHub = () => {
    window.location.href = `${API}/api/auth/github/start`
  }

  const loadGithubRepositories = async () => {
    setGithubLoading(true)
    setGithubError('')

    try {
      const response = await fetch(`${API}/api/auth/github/repositories`, {
        credentials: 'include',
      })
      const result = await response.json()

      if (!response.ok) {
        throw new Error(result.detail || `Repository request failed: HTTP ${response.status}`)
      }

      setGithubRepos(result.repositories || [])
      if (result.repositories?.length) {
        setSelectedRepo(result.repositories[0])
      } else {
        setSelectedRepo(null)
      }
    } catch (err) {
      setGithubError(err.message || 'Could not load GitHub repositories.')
    } finally {
      setGithubLoading(false)
    }
  }

  const disconnectGitHub = async () => {
    try {
      await fetch(`${API}/api/auth/logout`, {
        method: 'POST',
        credentials: 'include',
      })
    } finally {
      setGithubUser(null)
      setGithubRepos([])
      setSelectedRepo(null)
      setGithubError('')
    }
  }

  useEffect(() => {
    let active = true

    const checkConnection = async () => {
      try {
        const response = await fetch(`${API}/api/auth/me`, {
          credentials: 'include',
        })

        if (!response.ok) return

        const user = await response.json()
        if (!active || !user.connected) return

        setGithubUser(user)

        const reposResponse = await fetch(
          `${API}/api/auth/github/repositories`,
          { credentials: 'include' }
        )

        if (!reposResponse.ok) {
          throw new Error(`Repository request failed: HTTP ${reposResponse.status}`)
        }

        const reposData = await reposResponse.json()
        if (!active) return

        setGithubRepos(reposData.repositories || [])
        if (reposData.repositories?.length) {
          setSelectedRepo(reposData.repositories[0])
        }
      } catch (err) {
        if (active) setGithubError(err.message || 'Could not load GitHub account.')
      }
    }

    checkConnection()

    return () => {
      active = false
    }
  }, [])

  const loadInvestigation = useCallback(async () => {
    setLoading(true)
    setError('')

    try {
      const response = await fetch(`${demoBase}/result`)
      if (!response.ok) {
        throw new Error(
          response.status === 404
            ? 'The demo investigation has not been created yet. Start it again from Quick Start.'
            : `Result API returned HTTP ${response.status}`
        )
      }

      const resultData = await response.json()
      setData(resultData)
      setTimeline(resultData.timeline || [])
      setReport(resultData.report_markdown || '')
      setLastUpdated(new Date())
    } catch (err) {
      setError(err.message || 'Could not connect to DevGuardian backend.')
    } finally {
      setLoading(false)
    }
  }, [])


  const exploreDemo = async () => {
    setDemoStarting(true)
    setError('')
    setData(null)
    setTimeline([])
    setReport('')

    try {
      const response = await fetch(`${API}/api/demo/analyze`, {
        method: 'POST',
      })
      const result = await response.json().catch(() => ({}))

      if (!response.ok) {
        throw new Error(
          typeof result.detail === 'string'
            ? result.detail
            : result.detail?.message || `Demo could not start: HTTP ${response.status}`
        )
      }

      setDemoRunId(result.run_id)
      setShowDashboard(true)
    } catch (err) {
      setError(err.message || 'Could not start the demo investigation.')
    } finally {
      setDemoStarting(false)
    }
  }


  const uploadProject = async () => {
    if (!uploadFile) {
      setUploadError('Choose a ZIP file first.')
      return
    }

    if (!uploadFile.name.toLowerCase().endsWith('.zip')) {
      setUploadError('Only .zip files are supported.')
      return
    }

    if (uploadFile.size > 25 * 1024 * 1024) {
      setUploadError('ZIP uploads are limited to 25 MB.')
      return
    }

    setUploading(true)
    setUploadError('')
    setUploadResult(null)

    try {
      const formData = new FormData()
      formData.append('file', uploadFile)

      const response = await fetch(`${API}/api/projects/upload`, {
        method: 'POST',
        body: formData,
      })

      const result = await response.json()

      if (!response.ok) {
        const details = result.detail
        if (typeof details === 'string') {
          throw new Error(details)
        }
        if (details?.message) {
          throw new Error(details.message)
        }
        throw new Error(`Upload failed: HTTP ${response.status}`)
      }

      setUploadResult(result)
    } catch (err) {
      setUploadError(err.message || 'Could not upload the project.')
    } finally {
      setUploading(false)
    }
  }


  const analyzeUploadedProject = async () => {
    const projectId = uploadResult?.project_id

    if (!projectId) {
      setUploadError('No uploaded project was found.')
      return
    }

    setAnalysisStarting(true)
    setAnalysisError('')

    try {
      const response = await fetch(
        `${API}/api/projects/${projectId}/analyze`,
        { method: 'POST' }
      )

      const result = await response.json()

      if (!response.ok) {
        throw new Error(
          typeof result.detail === 'string'
            ? result.detail
            : result.detail?.message || `Analysis could not start: HTTP ${response.status}`
        )
      }

      setActiveProjectId(projectId)
      setProjectAnalysis({
        status: result.status || 'queued',
        current_step: 'queued',
        timeline: [],
      })
      setProjectMode(true)
      setShowDashboard(true)
    } catch (err) {
      setAnalysisError(err.message || 'Could not start project analysis.')
    } finally {
      setAnalysisStarting(false)
    }
  }

  const analyzeGithubRepository = async () => {
    if (!githubUser || !selectedRepo) {
      setGithubError('Connect GitHub and select a repository first.')
      return
    }

    setAnalysisStarting(true)
    setAnalysisError('')
    setGithubError('')

    try {
      const importResponse = await fetch(`${API}/api/github/import`, {
        method: 'POST',
        credentials: 'include',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          full_name: selectedRepo.full_name,
          branch: selectedRepo.default_branch,
        }),
      })

      const importResult = await importResponse.json()

      if (!importResponse.ok) {
        throw new Error(
          typeof importResult.detail === 'string'
            ? importResult.detail
            : importResult.detail?.message || `Repository import failed: HTTP ${importResponse.status}`
        )
      }

      const projectId = importResult.project_id

      if (!projectId) {
        throw new Error('Repository import did not return a project ID.')
      }

      const analysisResponse = await fetch(
        `${API}/api/projects/${projectId}/analyze`,
        {
          method: 'POST',
          credentials: 'include',
        }
      )

      const analysisResult = await analysisResponse.json()

      if (!analysisResponse.ok) {
        throw new Error(
          typeof analysisResult.detail === 'string'
            ? analysisResult.detail
            : analysisResult.detail?.message || `Analysis could not start: HTTP ${analysisResponse.status}`
        )
      }

      setActiveProjectId(projectId)
      setProjectAnalysis({
        status: analysisResult.status || 'queued',
        current_step: 'queued',
        timeline: [],
      })
      setProjectMode(true)
      setShowDashboard(true)

    } catch (err) {
      setAnalysisError(err.message || 'Could not import or analyze the GitHub repository.')
    } finally {
      setAnalysisStarting(false)
    }
  }
  // Refresh the uploaded project's investigation while it is running.
  useEffect(() => {
    if (!projectMode || !activeProjectId) return

    let stopped = false
    let timer

    const refresh = async () => {
      try {
        const response = await fetch(
          `${API}/api/projects/${activeProjectId}/analysis`,
          { credentials: 'include' }
        )

        if (!response.ok) {
          throw new Error(`Analysis API returned HTTP ${response.status}`)
        }

        const result = await response.json()
        if (stopped) return

        const analysis = result.analysis
        setProjectAnalysis(analysis)

        const terminalStatuses = [
          'recovered',
          'needs_human_review',
          'failed',
          'baseline_already_passing',
        ]

        if (analysis && terminalStatuses.includes(analysis.status)) {
          clearInterval(timer)
        }
      } catch (err) {
        if (!stopped) setAnalysisError(err.message)
      }
    }

    refresh()
    timer = setInterval(refresh, 2500)

    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [projectMode, activeProjectId])

  const execution = data?.execution

  const workflow = data?.workflow_run
  const failures = data?.failures || []
  const before = execution?.tests_before_summary || 'Not available'
  const after = execution?.tests_after_summary || 'Not available'
  const diff = execution?.patch_diff || ''
  const modifiedFiles = execution?.files_modified || []
  const demoStatus = execution?.status || workflow?.status || 'queued'
  const demoTerminal = ['recovered', 'needs_human_review', 'failed', 'baseline_already_passing'].includes(demoStatus)

  useEffect(() => {
    if (!showDashboard || projectMode || demoTerminal) return

    let stopped = false
    const refresh = async () => {
      try {
        const response = await fetch(`${demoBase}/result`)
        if (response.status === 404) return
        if (!response.ok) throw new Error(`Result API returned HTTP ${response.status}`)
        const resultData = await response.json()
        if (stopped) return
        setData(resultData)
        setTimeline(resultData.timeline || [])
        setReport(resultData.report_markdown || '')
        setLastUpdated(new Date())
        setError('')
      } catch (err) {
        if (!stopped) setError(err.message || 'Could not refresh the investigation.')
      } finally {
        if (!stopped) setLoading(false)
      }
    }

    refresh()
    const timer = setInterval(refresh, 2500)
    return () => {
      stopped = true
      clearInterval(timer)
    }
  }, [showDashboard, projectMode, demoTerminal, demoBase])

  if (!showDashboard) {
    return (
      <div className="min-h-screen bg-[#090d14] text-slate-200">
        <header className="flex h-20 items-center justify-between border-b border-white/[0.06] px-6 sm:px-12">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500 text-white">
              <ShieldCheck size={22} />
            </div>
            <div>
              <p className="font-semibold text-white">DevGuardian</p>
              <p className="text-[10px] tracking-widest text-slate-500">AUTONOMOUS DEBUGGING</p>
            </div>
          </div>
          <span className="text-xs text-emerald-400">AI-powered CI recovery</span>
        </header>

        <main className="mx-auto max-w-5xl px-6 py-16">
          <div className="mx-auto max-w-3xl text-center">
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-violet-400/20 bg-violet-400/[0.07] px-3 py-1.5 text-xs text-violet-300">
              <Sparkles size={14} /> From failed builds to verified fixes
            </div>
            <h1 className="text-4xl font-semibold leading-tight text-white sm:text-6xl">
              Your CI failed.
              <br />
              <span className="text-violet-400">Let DevGuardian investigate.</span>
            </h1>
            <p className="mx-auto mt-6 max-w-2xl text-sm leading-7 text-slate-400 sm:text-base">
              Investigate GitHub Actions failures, identify root causes, generate repairs
              and verify proposed changes in an isolated test runner when available.
            </p>
          </div>

          <div className="mt-14 grid gap-5 md:grid-cols-2">
            <section className="rounded-2xl border border-violet-400/30 bg-[#111722] p-7">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-violet-500/15 text-violet-300">
                <Activity size={23} />
              </div>
              <p className="mt-6 text-xs font-semibold tracking-widest text-violet-300">QUICK START</p>
              <h2 className="mt-2 text-xl font-semibold text-white">Explore the existing demo</h2>
              <p className="mt-3 text-sm leading-6 text-slate-400">
                Explore a real failed workflow, its AI investigation and proposed repair.
                No GitHub login required. Test verification is shown only when it actually runs.
              </p>
              <div className="mt-5 rounded-lg border border-white/[0.06] bg-[#090e16] p-3">
                <p className="text-xs text-slate-500">DEMO REPOSITORY</p>
                <p className="mt-1 text-sm text-slate-200">yashhasvi/devguardian-demo</p>
              </div>
              <button
                onClick={exploreDemo}
                disabled={demoStarting}
                className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-violet-500 px-5 py-3.5 text-sm font-semibold text-white hover:bg-violet-400 disabled:opacity-60"
              >
                {demoStarting ? <LoaderCircle size={17} className="animate-spin" /> : null}
                {demoStarting ? 'Opening demo...' : 'Explore existing demo'}
                {!demoStarting && <ArrowUpRight size={17} />}
              </button>
            </section>

            <section className="rounded-2xl border border-white/[0.08] bg-[#111722] p-7">
              <div className="flex h-12 w-12 items-center justify-center rounded-xl bg-slate-800 text-slate-300">
                <Code2 size={23} />
              </div>
              <p className="mt-6 text-xs font-semibold tracking-widest text-slate-500">YOUR WORKSPACE</p>
              <h2 className="mt-2 text-xl font-semibold text-white">Connect your GitHub</h2>
              <p className="mt-3 text-sm leading-6 text-slate-400">
                Authenticate securely, browse your repositories and choose which
                branch and workflow DevGuardian should monitor.
              </p>
              <div className="mt-5 rounded-lg border border-white/[0.06] bg-[#090e16] p-3">
                <p className="text-xs text-slate-500">GITHUB INTEGRATION</p>

                {githubUser ? (
                  <div className="mt-3">
                    <div className="flex items-center gap-3">
                      {githubUser.avatar_url && (
                        <img src={githubUser.avatar_url} alt="GitHub avatar" className="h-9 w-9 rounded-full" />
                      )}
                      <div>
                        <p className="text-sm font-medium text-emerald-400">Connected</p>
                        <p className="text-xs text-slate-300">@{githubUser.login}</p>
                      </div>
                      <button onClick={disconnectGitHub} className="ml-auto text-xs text-slate-500 hover:text-rose-400">
                        Disconnect
                      </button>
                    </div>

                    <div className="mt-4">
                      <label className="text-xs text-slate-400">Choose a repository</label>
                      <select
                        value={selectedRepo?.full_name || ''}
                        onChange={(event) => setSelectedRepo(
                          githubRepos.find(repo => repo.full_name === event.target.value) || null
                        )}
                        className="mt-2 w-full rounded-lg border border-white/10 bg-[#111722] px-3 py-3 text-sm text-white"
                      >
                        <option value="">Select a repository</option>
                        {githubRepos.map(repo => (
                          <option key={repo.id} value={repo.full_name}>
                            {repo.full_name}{repo.private ? ' (Private)' : ''}
                          </option>
                        ))}
                      </select>
                      <button
                        onClick={loadGithubRepositories}
                        disabled={githubLoading}
                        className="mt-2 text-xs text-violet-300 hover:text-violet-200 disabled:opacity-50"
                      >
                        {githubLoading ? 'Loading repositories...' : 'Refresh repositories'}
                      </button>
                      {selectedRepo && (
                        <p className="mt-2 text-xs text-emerald-400">
                          Selected: {selectedRepo.full_name} ? Default branch: {selectedRepo.default_branch}
                        </p>
                      )}
                      <button
                        onClick={analyzeGithubRepository}
                        disabled={!selectedRepo || analysisStarting}
                        className="mt-4 flex w-full items-center justify-center gap-2 rounded-xl bg-violet-500 px-5 py-3 text-sm font-semibold text-white hover:bg-violet-400 disabled:cursor-not-allowed disabled:opacity-50"
                      >
                        {analysisStarting ? 'Importing and analyzing...' : 'Analyze Repository'}
                      </button>

                      {analysisError && (
                        <p className="mt-3 text-xs text-rose-400">{analysisError}</p>
                      )}
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 text-sm text-slate-400">No GitHub account connected yet.</p>
                )}

                {githubError && <p className="mt-3 text-xs text-rose-400">{githubError}</p>}
              </div>

              {!githubUser && (
                <button
                  onClick={connectGitHub}
                  className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-violet-500 px-5 py-3.5 text-sm font-semibold text-white hover:bg-violet-400"
                >
                  Connect GitHub <ArrowUpRight size={17} />
                </button>
              )}
              {githubUser && (
                <p className="mt-3 text-center text-xs text-emerald-400">
                  Your GitHub account is connected.
                </p>
              )}
            </section>
          </div>


          <section className="mt-8 rounded-2xl border border-violet-400/20 bg-[#111722] p-7">
            <div className="flex items-center gap-3">
              <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-violet-500/15 text-violet-300">
                <Code2 size={22} />
              </div>
              <div>
                <p className="text-xs font-semibold tracking-widest text-violet-300">UPLOAD WORKSPACE</p>
                <h2 className="mt-1 text-xl font-semibold text-white">Analyze your own project</h2>
              </div>
            </div>

            <p className="mt-3 text-sm leading-6 text-slate-400">
              Upload a ZIP archive of your Python project. DevGuardian will inspect its structure
              and check whether it is compatible with the current Python + pytest workflow.
            </p>

            <div className="mt-5 rounded-xl border border-dashed border-white/15 bg-[#090e16] p-5">
              <label className="block text-sm font-medium text-slate-200">
                Choose project ZIP
              </label>
              <input
                type="file"
                accept=".zip,application/zip"
                onChange={(event) => {
                  setUploadFile(event.target.files?.[0] || null)
                  setUploadResult(null)
                  setUploadError('')
                }}
                className="mt-3 block w-full text-sm text-slate-400 file:mr-4 file:rounded-lg file:border-0 file:bg-violet-500 file:px-4 file:py-2 file:text-sm file:font-semibold file:text-white hover:file:bg-violet-400"
              />
              <p className="mt-2 text-xs text-slate-500">ZIP only ? Maximum size 25 MB</p>
              {uploadFile && (
                <p className="mt-3 text-xs text-violet-300">
                  Selected: {uploadFile.name} ? {(uploadFile.size / (1024 * 1024)).toFixed(2)} MB
                </p>
              )}
            </div>

            <button
              onClick={uploadProject}
              disabled={!uploadFile || uploading}
              className="mt-5 flex w-full items-center justify-center gap-2 rounded-xl bg-violet-500 px-5 py-3.5 text-sm font-semibold text-white hover:bg-violet-400 disabled:cursor-not-allowed disabled:opacity-50 sm:w-auto"
            >
              {uploading && <LoaderCircle size={17} className="animate-spin" />}
              {uploading ? 'Uploading and scanning...' : 'Upload and scan project'}
              {!uploading && <ArrowUpRight size={17} />}
            </button>

            {uploadError && (
              <div className="mt-4 rounded-lg border border-rose-500/20 bg-rose-500/10 p-4 text-sm text-rose-300">
                {uploadError}
              </div>
            )}

            {uploadResult && (
              <div className="mt-6 rounded-xl border border-emerald-500/20 bg-emerald-500/[0.04] p-5">
                <div className="flex items-center gap-2 text-emerald-300">
                  <CheckCircle2 size={19} />
                  <h3 className="font-semibold">Project uploaded successfully</h3>
                </div>

                <p className="mt-2 text-sm text-slate-300">
                  {uploadResult.project_name} ? {uploadResult.filename}
                </p>
                <p className="mt-1 break-all text-xs text-slate-500">
                  Project ID: {uploadResult.project_id}
                </p>

                <div className="mt-5 grid gap-3 sm:grid-cols-2">
                  <div className="rounded-lg bg-[#090e16] p-3">
                    <p className="text-xs text-slate-500">LOCAL ANALYSIS</p>
                    <p className={`mt-1 text-sm font-semibold ${
                      uploadResult.readiness?.ready_for_local_analysis
                        ? 'text-emerald-400' : 'text-rose-400'
                    }`}>
                      {uploadResult.readiness?.ready_for_local_analysis ? 'Ready' : 'Not ready'}
                    </p>
                  </div>
                  <div className="rounded-lg bg-[#090e16] p-3">
                    <p className="text-xs text-slate-500">GITHUB MONITORING</p>
                    <p className={`mt-1 text-sm font-semibold ${
                      uploadResult.readiness?.ready_for_github_monitoring
                        ? 'text-emerald-400' : 'text-amber-400'
                    }`}>
                      {uploadResult.readiness?.ready_for_github_monitoring
                        ? 'Ready' : 'Workflow required'}
                    </p>
                  </div>
                </div>

                <div className="mt-5 space-y-3">
                  <p className="text-xs font-semibold tracking-wider text-slate-400">
                    COMPATIBILITY CHECKS
                  </p>
                  {(uploadResult.readiness?.checks || []).map((check) => (
                    <div key={check.name} className="flex items-start gap-3 rounded-lg bg-[#090e16] p-3">
                      {check.status === 'passed'
                        ? <CheckCircle2 size={17} className="mt-0.5 shrink-0 text-emerald-400" />
                        : check.status === 'optional'
                          ? <AlertCircle size={17} className="mt-0.5 shrink-0 text-amber-400" />
                          : <XCircle size={17} className="mt-0.5 shrink-0 text-rose-400" />}
                      <div className="min-w-0">
                        <p className="text-sm font-medium text-slate-200">{check.name}</p>
                        <p className="mt-1 text-xs text-slate-500">{check.details}</p>
                      </div>
                      <span className={`ml-auto text-xs capitalize ${
                        check.status === 'passed' ? 'text-emerald-400'
                          : check.status === 'optional' ? 'text-amber-400'
                            : 'text-rose-400'
                      }`}>
                        {check.status}
                      </span>
                    </div>
                  ))}
                </div>

                <p className="mt-5 text-xs leading-5 text-slate-400">
                  {uploadResult.message}
                  {' '}Your project files are ready for isolated analysis.
                </p>

                {uploadResult.readiness?.ready_for_local_analysis && (
                  <div className="mt-5">
                    <button
                      onClick={analyzeUploadedProject}
                      disabled={analysisStarting}
                      className="flex w-full items-center justify-center gap-2 rounded-xl bg-violet-500 px-5 py-3.5 text-sm font-semibold text-white hover:bg-violet-400 disabled:opacity-50 sm:w-auto"
                    >
                      {analysisStarting && <LoaderCircle size={17} className="animate-spin" />}
                      {analysisStarting ? 'Starting investigation...' : 'Analyze project'}
                      {!analysisStarting && <ArrowUpRight size={17} />}
                    </button>
                    {analysisError && (
                      <p className="mt-3 text-sm text-rose-300">{analysisError}</p>
                    )}
                  </div>
                )}

                <button
                  onClick={() => {
                    setUploadFile(null)
                    setUploadResult(null)
                    setUploadError('')
                    setAnalysisError('')
                  }}
                  className="mt-4 rounded-lg border border-white/10 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-white/5"
                >
                  Upload another project
                </button>
              </div>
            )}
          </section>

          <section className="mt-8 rounded-2xl border border-white/[0.07] bg-[#0e141f] p-6">
            <div className="flex items-center gap-2">
              <ShieldCheck size={18} className="text-emerald-400" />
              <h2 className="text-sm font-semibold text-white">Repository compatibility checklist</h2>
            </div>
            <p className="mt-2 text-sm text-slate-400">
              Current support: Python repositories using pytest.
            </p>
            <div className="mt-5 grid gap-3 sm:grid-cols-2">
              {[
                ['Python source files', 'For example, app.py'],
                ['pytest test suite', 'A tests/ directory with test files'],
                ['requirements.txt', 'If external dependencies are needed'],
                ['GitHub Actions workflow', 'Inside .github/workflows/'],
              ].map(([title, description]) => (
                <div key={title} className="flex items-start gap-3 rounded-lg bg-[#111722] p-3">
                  <CheckCircle2 size={17} className="mt-0.5 shrink-0 text-emerald-400" />
                  <div>
                    <p className="text-sm font-medium text-slate-200">{title}</p>
                    <p className="mt-1 text-xs text-slate-500">{description}</p>
                  </div>
                </div>
              ))}
            </div>
            <div className="mt-5 rounded-lg border border-amber-400/15 bg-amber-400/[0.05] p-4">
              <p className="text-xs font-semibold text-amber-300">Security reminder</p>
              <p className="mt-1 text-xs leading-5 text-slate-400">
                Never commit .env files, passwords, API keys, access tokens or private credentials.
              </p>
            </div>
          </section>

          {error && (
            <div className="mt-6 rounded-xl border border-rose-500/20 bg-rose-500/10 p-4 text-sm text-rose-300">
              {error}
            </div>
          )}

          <footer className="mt-12 text-center text-xs text-slate-600">
            DevGuardian | AI investigation | Evidence-based test verification
          </footer>
        </main>
      </div>
    )
  }


  if (showDashboard && projectMode) {
    const analysis = projectAnalysis
    const status = analysis?.status || 'queued'
    const running = ['queued', 'running'].includes(status)
    const recovered = status === 'recovered'
    const passedAlready = status === 'baseline_already_passing'
    const timelineEvents = analysis?.timeline || []
    const files = analysis?.files_modified || []

    const beforeSummary = analysis?.tests_before_summary || 'Awaiting original test results'
    const afterSummary = analysis?.tests_after_summary || (
      status === 'needs_human_review'
        ? 'Not run - Docker unavailable; patch is unverified'
        : 'Awaiting test results'
    )

    const steps = [
      ['baseline', 'Run original tests when a runner is available'],
      ['context', 'Collect project source and test context'],
      ['analysis', 'Investigate failure with Groq'],
      ['verification', 'Verify proposed repair'],
      ['review', 'Human review / final outcome'],
      ['completed', 'Save investigation report'],
    ]


    return (
      <div className="min-h-screen bg-[#090d14] text-slate-200">
        <header className="flex min-h-[76px] flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4 sm:px-8">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-violet-500 text-white">
              <ShieldCheck size={21} />
            </div>
            <div>
              <p className="font-semibold text-white">DevGuardian</p>
              <p className="text-xs text-slate-500">PROJECT INVESTIGATION</p>
            </div>
          </div>
          <button
            onClick={() => setShowDashboard(false)}
            className="rounded-lg border border-white/10 px-4 py-2 text-xs text-slate-300 hover:bg-white/5"
          >
            â† Back to workspace
          </button>
        </header>

        <main className="mx-auto max-w-6xl space-y-7 p-5 sm:p-8">
          <section>
            <div className="flex flex-wrap items-center gap-3">
              <h1 className="text-2xl font-semibold text-white sm:text-3xl">
                Project investigation
              </h1>
              <StatusPill status={status} />
            </div>
            <p className="mt-2 break-all text-sm text-slate-400">
              {uploadResult?.project_name || 'Uploaded project'} ? {activeProjectId}
            </p>
            <p className="mt-2 text-sm text-slate-500">
              AI-assisted debugging with isolated test verification when a runner is available. The uploaded original is not modified.
            </p>
          </section>

          {analysisError && (
            <div className="rounded-xl border border-rose-500/20 bg-rose-500/10 p-4 text-sm text-rose-300">
              {analysisError}
            </div>
          )}

          <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatCard
              icon={Activity}
              label="Investigation status"
              value={status.replaceAll('_', ' ')}
              detail={analysis?.current_step || 'Waiting for backend'}
              tone={recovered ? 'green' : 'purple'}
            />
            <StatCard
              icon={XCircle}
              label="Original tests"
              value={beforeSummary.toLowerCase().includes('not run')
                ? 'Not run'
                : beforeSummary.match(/(\d+) failed/)?.[1] ?? 'N/A'}
              detail={beforeSummary}
              tone="red"
            />
            <StatCard
              icon={CheckCircle2}
              label="Tests after repair"
              value={afterSummary.toLowerCase().includes('not run')
                ? 'Not run'
                : afterSummary.match(/(\d+) passed/)?.[1] ?? 'N/A'}
              detail={afterSummary}
              tone={afterSummary.toLowerCase().includes('not run') ? 'default' : 'green'}
            />
            <StatCard
              icon={Sparkles}
              label="AI confidence estimate"
              value={analysis?.confidence > 0
                ? `${Math.round(analysis.confidence * 100)}%`
                : 'Not provided'}
              detail="Model estimate only; not a measure of test verification"
              tone="purple"
            />
          </section>

          <section className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
            <SectionTitle
              icon={Activity}
              title="Investigation progress"
              subtitle={running ? 'Automatically refreshing from the backend' : 'Investigation status'}
            />
            <div className="space-y-4">
              {steps.map(([key, label]) => {
                const event = [...timelineEvents].reverse().find(item => item.step_key === key)
                const done = event?.status === 'completed' || (key === 'completed' && !running)
                const active = event?.status === 'running' && running

                return (
                  <div key={key} className="flex items-center gap-3">
                    <div className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ${
                      done ? 'bg-emerald-400/10 text-emerald-400'
                        : active ? 'bg-amber-400/10 text-amber-400'
                          : 'bg-slate-800 text-slate-500'
                    }`}>
                      {done ? <Check size={15} /> : active
                        ? <LoaderCircle size={15} className="animate-spin" />
                        : <Circle size={10} />}
                    </div>
                    <div className="min-w-0 flex-1">
                      <p className="text-sm text-slate-200">{label}</p>
                      {event?.details && (
                        <p className="mt-1 break-words text-xs text-slate-500">{event.details}</p>
                      )}
                    </div>
                    <span className="text-xs capitalize text-slate-500">
                      {event?.status || 'Pending'}
                    </span>
                  </div>
                )
              })}
            </div>
            {running && (
              <p className="mt-5 flex items-center gap-2 text-xs text-violet-300">
                <LoaderCircle size={14} className="animate-spin" />
                DevGuardian is working. This view refreshes automatically.
              </p>
            )}
          </section>

          {analysis && (
            <>
              <section className="grid gap-5 xl:grid-cols-2">
                <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                  <SectionTitle
                    icon={Bot}
                    title="AI root cause analysis"
                    subtitle="Explanation from the repair agent"
                  />
                  <div className="rounded-lg border border-violet-400/15 bg-violet-400/[0.05] p-4">
                    <p className="text-sm leading-7 text-slate-300">
                      {analysis.root_cause || 'Root cause analysis is pending.'}
                    </p>
                  </div>
                  {files.map(file => (
                    <p key={file} className="mt-3 flex items-center gap-2 text-xs text-slate-400">
                      <FileCode2 size={14} className="text-violet-400" />
                      {file}
                    </p>
                  ))}
                </div>

                <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                  <SectionTitle
                    icon={ShieldCheck}
                    title="Test verification"
                    subtitle="Actual original and proposed code test results"
                  />
                  <div className={`rounded-lg border p-4 ${
                    recovered
                      ? 'border-emerald-500/20 bg-emerald-500/[0.06]'
                      : 'border-white/[0.07] bg-[#090e16]'
                  }`}>
                    <p className={`text-sm font-semibold ${
                      recovered ? 'text-emerald-300' : 'text-slate-200'
                    }`}>
                      {recovered ? 'Repair verified' :
                        passedAlready ? 'No repair needed' :
                          status === 'needs_human_review' ? 'Human review required - not verified' :
                            status === 'failed' ? 'Investigation failed' :
                              'Verification pending'}
                    </p>
                    <p className="mt-2 text-xs text-slate-400">
                      {passedAlready
                        ? 'The original tests already passed.'
                        : recovered
                          ? 'The proposed repair passed Docker verification.'
                          : status === 'needs_human_review'
                            ? 'Review the proposed patch carefully. Docker has not verified this change.'
                            : 'The backend will display the actual verification outcome here.'}
                    </p>
                  </div>
                  <div className="mt-5 space-y-3">
                    <div>
                      <p className="mb-1 text-xs text-slate-500">Before repair</p>
                      <p className="text-sm text-slate-300">{beforeSummary}</p>
                    </div>
                    <div>
                      <p className="mb-1 text-xs text-slate-500">After repair</p>
                      <p className="text-sm text-slate-300">{afterSummary}</p>
                    </div>
                  </div>
                </div>
              </section>

              <section className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                <SectionTitle
                  icon={Code2}
                  title="Proposed code change"
                  subtitle="AI-generated patch; original uploaded files remain unchanged"
                />
                <div className="max-h-[500px] overflow-auto rounded-lg border border-white/[0.06] bg-[#090e16] p-4">
                  {analysis.patch_diff ? (
                    <pre className="whitespace-pre-wrap break-words text-xs leading-7 text-slate-300">
                      {analysis.patch_diff}
                    </pre>
                  ) : (
                    <p className="text-sm text-slate-500">No patch diff available yet.</p>
                  )}
                </div>
              </section>

              <section className="grid gap-5 xl:grid-cols-2">
                <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                  <SectionTitle icon={GitBranch} title="Investigation timeline" />
                  <Timeline events={timelineEvents} />
                </div>
                <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                  <SectionTitle icon={Terminal} title="Investigation report" />
                  <div className="max-h-[440px] overflow-auto rounded-lg bg-[#090e16] p-4">
                    <pre className="whitespace-pre-wrap break-words text-xs leading-6 text-slate-400">
                      {analysis.report_markdown || 'The report will appear when the investigation finishes.'}
                    </pre>
                  </div>
                </div>
              </section>
            </>
          )}

          <footer className="border-t border-white/[0.06] pt-5 text-xs text-slate-600">
            DevGuardian ? Groq AI ? Docker verification ? Project ID: {activeProjectId}
          </footer>
        </main>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-[#090d14] text-slate-200">
      <div className="flex min-h-screen">
        <aside className="hidden w-64 shrink-0 border-r border-white/[0.06] bg-[#0c111b] lg:flex lg:flex-col">
          <div className="flex h-[76px] items-center gap-3 border-b border-white/[0.06] px-6">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-violet-500 text-white shadow-lg shadow-violet-500/20">
              <ShieldCheck size={21} />
            </div>
            <div>
              <p className="text-[15px] font-semibold tracking-tight text-white">DevGuardian</p>
              <p className="text-[10px] tracking-[0.18em] text-slate-500">AUTONOMOUS DEBUGGING</p>
            </div>
          </div>

          <div className="px-4 py-6">
            <p className="mb-3 px-3 text-[10px] font-semibold tracking-[0.16em] text-slate-600">WORKSPACE</p>
            <div className="flex items-center gap-3 rounded-lg bg-violet-500/10 px-3 py-3 text-violet-300">
              <LayoutDashboard size={17} />
              <span className="text-sm font-medium">Overview</span>
            </div>
            <div className="mt-2 flex items-center gap-3 rounded-lg px-3 py-3 text-slate-500">
              <GitBranch size={17} />
              <span className="text-sm">Repositories</span>
            </div>
            <div className="mt-2 flex items-center gap-3 rounded-lg px-3 py-3 text-slate-500">
              <Activity size={17} />
              <span className="text-sm">Investigations</span>
            </div>
          </div>

          <div className="mx-4 border-t border-white/[0.06]" />
          <div className="px-4 py-6">
            <p className="mb-3 px-3 text-[10px] font-semibold tracking-[0.16em] text-slate-600">CURRENT REPOSITORY</p>
            <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-3">
              <div className="flex items-center gap-2">
                <GitBranch size={15} className="text-slate-400" />
                <span className="text-xs font-medium text-slate-200">devguardian-demo</span>
              </div>
              <div className="mt-3 flex items-center gap-2 text-[11px] text-slate-500">
                <span className="h-2 w-2 rounded-full bg-emerald-400" />
                Connected repository
              </div>
            </div>
          </div>

          <div className="mt-auto border-t border-white/[0.06] p-5">
            <div className="flex items-center gap-2 text-xs text-slate-500">
              <span className="h-2 w-2 rounded-full bg-emerald-400" />
              DevGuardian API
              <span className="ml-auto text-emerald-400">Local</span>
            </div>
            <p className="mt-2 text-[10px] text-slate-600">Development environment</p>
          </div>
        </aside>

        <main className="min-w-0 flex-1">
          <header className="flex min-h-[76px] flex-wrap items-center justify-between gap-3 border-b border-white/[0.06] px-5 py-4 sm:px-8">
            <div>
              <div className="flex items-center gap-2 text-xs text-slate-500">
                <span>Workspace</span><ChevronRight size={12} /><span>Investigations</span>
              </div>
              <h1 className="mt-1 text-lg font-semibold tracking-tight text-white">Investigation overview</h1>
            </div>
            <div className="flex items-center gap-3">
              <button
                onClick={() => setShowDashboard(false)}
                className="rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 transition hover:bg-white/5"
              >
                â† Back to home
              </button>

              <span className="hidden text-xs text-slate-500 sm:block">
                {lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : 'Awaiting data'}
              </span>
              <button onClick={loadInvestigation} disabled={loading}
                className="inline-flex items-center gap-2 rounded-lg border border-white/10 bg-[#141c29] px-3 py-2 text-xs font-medium text-slate-300 transition hover:bg-[#1c2737] disabled:opacity-50">
                <RefreshCw size={14} className={loading ? 'animate-spin' : ''} />
                Refresh
              </button>
              <a href={`https://github.com/${REPO}/actions/runs/${demoRunId || RUN_ID}`} target="_blank" rel="noreferrer"
                className="inline-flex items-center gap-2 rounded-lg bg-violet-500 px-3 py-2 text-xs font-semibold text-white transition hover:bg-violet-400">
                <GitBranch size={14} /> GitHub <ArrowUpRight size={13} />
              </a>
            </div>
          </header>

          <div className="mx-auto max-w-[1500px] space-y-7 p-5 sm:p-8">
            {error && (
              <div className="flex flex-col gap-3 rounded-xl border border-rose-500/20 bg-rose-500/[0.07] p-4 sm:flex-row sm:items-center sm:justify-between">
                <div className="flex items-start gap-3">
                  <AlertCircle className="mt-0.5 shrink-0 text-rose-400" size={18} />
                  <div>
                    <p className="text-sm font-medium text-rose-300">Could not load investigation data</p>
                    <p className="mt-1 text-xs text-rose-300/70">{error}</p>
                    <p className="mt-1 text-xs text-slate-500">Check that FastAPI is running on 127.0.0.1:8000.</p>
                  </div>
                </div>
                <button onClick={loadInvestigation} className="rounded-lg border border-rose-400/20 px-3 py-2 text-xs text-rose-300 hover:bg-rose-400/10">Try again</button>
              </div>
            )}

            {loading && !data ? (
              <div className="flex min-h-[420px] flex-col items-center justify-center gap-3 text-slate-500">
                <LoaderCircle size={28} className="animate-spin text-violet-400" />
                <p className="text-sm">Loading investigation from DevGuardian API...</p>
              </div>
            ) : data ? (
              <>
                <section className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
                  <div>
                    <div className="mb-3 flex flex-wrap items-center gap-2">
                      <StatusPill status={workflow?.status || execution?.status} />
                      <span className="rounded-full border border-white/[0.08] px-2.5 py-1 text-xs text-slate-400">GitHub Actions</span>
                      <span className="rounded-full border border-white/[0.08] px-2.5 py-1 text-xs text-slate-400">Run #{workflow?.github_run_id || demoRunId || RUN_ID}</span>
                    </div>
                    <h2 className="text-2xl font-semibold tracking-tight text-white sm:text-3xl">
                      {demoStatus === 'recovered' ? 'Your build is recovered.' :
                        demoStatus === 'needs_human_review' ? 'Human review required.' :
                          demoStatus === 'failed' ? 'Investigation failed.' :
                            demoStatus === 'baseline_already_passing' ? 'No repair was needed.' :
                              'Investigating the failed workflow.'}
                    </h2>
                    <p className="mt-2 text-sm text-slate-400">
                      {demoStatus === 'recovered'
                        ? 'The proposed repair passed isolated Docker verification.'
                        : demoStatus === 'needs_human_review'
                          ? 'A repair proposal is available, but this environment did not verify it.'
                          : demoStatus === 'failed'
                            ? 'The investigation could not complete. Review the error details below.'
                            : 'DevGuardian is collecting workflow evidence and investigating the failure.'}
                    </p>
                  </div>
                  <div className="text-left md:text-right">
                    <p className="text-xs text-slate-500">Repository</p>
                    <p className="mt-1 flex items-center gap-2 text-sm font-medium text-slate-200 md:justify-end">
                      <GitBranch size={15} /> {data.repository || REPO}
                    </p>
                    <p className="mt-1 text-xs text-slate-500">Branch: {workflow?.branch || 'Ã¢â‚¬â€'}</p>
                  </div>
                </section>

                <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                  <StatCard icon={Sparkles} label="AI confidence" value={execution?.confidence != null ? `${Math.round(execution.confidence * 100)}%` : 'Ã¢â‚¬â€'} detail="Root-cause analysis confidence" tone="purple" />
                  <StatCard icon={XCircle} label="Failed tests before" value={before.match(/(\d+) failed/)?.[1] ?? 'Ã¢â‚¬â€'} detail={before} tone="red" />
                  <StatCard icon={CheckCircle2} label="Tests passed after" value={after.match(/(\d+) passed/)?.[1] ?? 'Ã¢â‚¬â€'} detail={after} tone="green" />
                  <StatCard icon={Zap} label="Repair attempts" value={report.match(/Repair attempts:\s*`?(\d+)/i)?.[1] ?? 'Ã¢â‚¬â€'} detail="AI repair attempts recorded" tone="default" />
                </section>

                <section className="grid gap-5 xl:grid-cols-[1.35fr_0.85fr]">
                  <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                    <SectionTitle icon={Bot} title="AI root cause analysis" subtitle="Explanation generated by the repair agent" />
                    <div className="rounded-lg border border-violet-400/15 bg-violet-400/[0.05] p-4">
                      <div className="mb-2 flex items-center gap-2 text-xs font-medium text-violet-300">
                        <Sparkles size={14} /> Root cause identified
                      </div>
                      <p className="text-sm leading-7 text-slate-300">{execution?.root_cause || 'No root cause was returned by the API.'}</p>
                    </div>
                    <div className="mt-4 flex flex-wrap gap-2">
                      {modifiedFiles.map(file => (
                        <span key={file} className="inline-flex items-center gap-2 rounded-md border border-white/[0.08] bg-[#0b111b] px-3 py-2 text-xs text-slate-300">
                          <FileCode2 size={14} className="text-violet-400" /> {file}
                        </span>
                      ))}
                    </div>
                    {failures.length > 0 && (
                      <div className="mt-5 border-t border-white/[0.06] pt-4">
                        <p className="mb-2 text-xs font-medium text-slate-400">Detected failure</p>
                        {failures.map(failure => (
                          <div key={failure.id} className="flex flex-wrap items-center justify-between gap-2 text-xs">
                            <span className="text-rose-300">{failure.failed_test}</span>
                            <span className="rounded bg-rose-400/10 px-2 py-1 text-rose-300">{failure.error_type}</span>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>

                  <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                    <SectionTitle icon={ShieldCheck} title="Test verification" subtitle="Actual original and patched test results" />
                    <div className={`flex items-center gap-3 rounded-lg border p-4 ${
                      demoStatus === 'recovered'
                        ? 'border-emerald-500/15 bg-emerald-500/[0.06]'
                        : 'border-white/[0.07] bg-[#090e16]'
                    }`}>
                      <div className={`rounded-full p-2 ${
                        demoStatus === 'recovered' ? 'bg-emerald-400/10 text-emerald-400' : 'bg-amber-400/10 text-amber-300'
                      }`}>
                        {demoStatus === 'recovered' ? <CheckCircle2 size={22} /> : <AlertCircle size={22} />}
                      </div>
                      <div>
                        <p className="text-sm font-semibold text-slate-200">
                          {demoStatus === 'recovered' ? 'Repair verified' :
                            demoStatus === 'needs_human_review' ? 'Not verified - human review required' :
                              demoStatus === 'failed' ? 'Verification unavailable' :
                                'Verification in progress'}
                        </p>
                        <p className="mt-1 text-xs text-slate-400">
                          {demoStatus === 'recovered'
                            ? 'The patched project passed isolated Docker tests.'
                            : demoStatus === 'needs_human_review'
                              ? 'The proposed patch has not been executed in this environment.'
                              : 'Results will appear when the investigation finishes.'}
                        </p>
                      </div>
                    </div>
                    <div className="mt-5 space-y-4">
                      <div>
                        <p className="text-xs text-slate-400">Before repair</p>
                        <p className="mt-1 text-sm text-slate-300">{before}</p>
                      </div>
                      <div>
                        <p className="text-xs text-slate-400">After repair</p>
                        <p className="mt-1 text-sm text-slate-300">
                          {execution?.tests_after_summary || (demoStatus === 'needs_human_review' ? 'Not run - Docker unavailable; patch is unverified.' : 'Awaiting verification.')}
                        </p>
                      </div>
                    </div>
                    <div className="mt-5 border-t border-white/[0.06] pt-4">
                      <p className="text-xs text-slate-500">Execution status</p>
                      <p className="mt-1 text-sm font-medium text-emerald-400">{execution?.status || 'Ã¢â‚¬â€'}</p>
                      <p className="mt-1 text-xs text-slate-500">Current step: {execution?.current_step || 'Ã¢â‚¬â€'}</p>
                    </div>
                  </div>
                </section>

                <section className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                  <SectionTitle icon={Code2} title="Proposed code change" subtitle="Patch generated by the AI repair agent" action={<span className="rounded-md bg-slate-800 px-2.5 py-1 text-[11px] text-slate-400">app.py</span>} />
                  <div className="overflow-x-auto rounded-lg border border-white/[0.06] bg-[#090e16] p-4">
                    {diff ? (
                      <pre className="text-xs leading-7">
                        {diff.split('\n').map((line, index) => (
                          <div key={index} className={`whitespace-pre ${
                            line.startsWith('+') ? 'bg-emerald-400/[0.08] text-emerald-300'
                              : line.startsWith('-') ? 'bg-rose-400/[0.08] text-rose-300'
                                : line.startsWith('@@') ? 'text-violet-300' : 'text-slate-400'
                          }`}>
                            <span className="mr-4 inline-block w-5 select-none text-right text-slate-600">{index + 1}</span>{line || ' '}
                          </div>
                        ))}
                      </pre>
                    ) : <p className="text-sm text-slate-500">No patch diff available.</p>}
                  </div>
                  <div className="mt-3 flex flex-wrap gap-4 text-[11px] text-slate-500">
                    <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm bg-emerald-400" /> Added / corrected</span>
                    <span className="flex items-center gap-1.5"><span className="h-2 w-2 rounded-sm bg-rose-400" /> Removed / incorrect</span>
                  </div>
                </section>

                <section className="grid gap-5 xl:grid-cols-2">
                  <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                    <SectionTitle icon={GitBranch} title="Investigation timeline" subtitle={`${timeline.length} events recorded by backend`} />
                    <Timeline events={timeline} />
                  </div>

                  <div className="rounded-xl border border-white/[0.07] bg-[#111722] p-5">
                    <SectionTitle icon={Terminal} title="Investigation report" subtitle="Persisted report from the backend" />
                    <div className="max-h-[440px] overflow-auto rounded-lg border border-white/[0.06] bg-[#090e16] p-4">
                      {report ? (
                        <pre className="whitespace-pre-wrap break-words font-mono text-xs leading-6 text-slate-400">{report}</pre>
                      ) : <p className="text-sm text-slate-500">No report available.</p>}
                    </div>
                  </div>
                </section>

                <footer className="flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.06] pt-5 text-xs text-slate-600">
                  <span className="flex items-center gap-2"><ShieldCheck size={14} /> Powered by DevGuardian Ã‚Â· AI + Docker verification</span>
                  <span>Run ID: {workflow?.github_run_id || demoRunId || RUN_ID}</span>
                </footer>
              </>
            ) : null}
          </div>
        </main>
      </div>
    </div>
  )
}

export default App





