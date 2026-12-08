import { useEffect, useRef, useState } from 'react'
import { signIn, signOut, getCurrentUser, getAccessToken } from './auth'

const suggestions = [
  'Explain the bond accounting process in 01_01_bond_accounting_golden.xlsx. Summarise its key entries, calculations, and important details.',
  'Analyse 02_01_cash_sweep_golden.xlsx. Explain the cash sweep calculations, inputs, and resulting figures.'
]

const API = import.meta.env.VITE_SIGNALX_API_URL
const MAX_SIZE = 20 * 1024 * 1024

const TYPES = {
  '.pdf': 'application/pdf',
  '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
  '.xlsx': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
}

function sessionId() {
  let id = sessionStorage.getItem('signalx_session')
  if (!id) {
    id = crypto.randomUUID()
    sessionStorage.setItem('signalx_session', id)
  }
  return id
}

async function agentRequest(payload) {
  const response = await fetch(API, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      Authorization: `Bearer ${getAccessToken()}`,
      'X-Amzn-Bedrock-AgentCore-Runtime-Session-Id': sessionId()
    },
    body: JSON.stringify(payload)
  })

  const data = await response.json().catch(() => ({}))
  if (!response.ok) {
    throw new Error(data.message || data.error || `Agent request failed: ${response.status}`)
  }
  return data
}

export default function App() {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(true)
  const [workspace, setWorkspace] = useState(null)
  const [personalWorkspaceId, setPersonalWorkspaceId] = useState(null)
  const [messages, setMessages] = useState([])
  const [input, setInput] = useState('')
  const [error, setError] = useState('')
  const [files, setFiles] = useState([])
  const [uploading, setUploading] = useState(false)
  const [uploadStatus, setUploadStatus] = useState('')
  const [isThinking, setIsThinking] = useState(false)
  const [thinkingSeconds, setThinkingSeconds] = useState(0)
  const fileInput = useRef(null)
  const bottom = useRef(null)

  useEffect(() => {
    setUser(getCurrentUser())
    setLoading(false)
  }, [])

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages])

  useEffect(() => {
    if (!isThinking) return

    const timer = setInterval(() => {
      setThinkingSeconds(seconds => seconds + 1)
    }, 1000)

    return () => clearInterval(timer)
  }, [isThinking])

  const thinkingLabel = thinkingSeconds < 12
    ? 'Searching available documents'
    : thinkingSeconds < 35
      ? 'Reviewing relevant evidence'
      : 'Preparing your response'

  async function sendMessage(value = input) {
    const message = value.trim()
    if (!message || isThinking || !['sample', 'personal'].includes(workspace)) return

    if (workspace === 'personal' && !personalWorkspaceId) {
      setError('Upload and index a document before asking questions.')
      return
    }

    setInput('')
    setError('')
    setThinkingSeconds(0)
    setIsThinking(true)
    setMessages(old => [...old, { role: 'user', content: message }])

    try {
      const payload = workspace === 'personal'
        ? { prompt: message, workspace: 'personal', workspace_id: personalWorkspaceId }
        : { prompt: message }

      const data = await agentRequest(payload)

      setMessages(old => [...old, {
        role: 'assistant',
        content: data.answer || data.response || 'No answer returned.',
        sources: data.sources || []
      }])
    } catch (err) {
      setError(err.message || 'Could not reach SignalX.')
    } finally {
      setIsThinking(false)
    }
  }

  async function uploadFiles(event) {
    const selected = Array.from(event.target.files || [])
    event.target.value = ''
    if (!selected.length) return

    setError('')
    setUploadStatus('')
    setUploading(true)

    try {
      let activeWorkspaceId = personalWorkspaceId

      for (const file of selected) {
        const extension = '.' + file.name.split('.').pop().toLowerCase()
        const contentType = TYPES[extension]

        if (!contentType) throw new Error(`${file.name}: only PDF, DOCX and XLSX are supported.`)
        if (file.size === 0 || file.size > MAX_SIZE) {
          throw new Error(`${file.name}: file must be between 1 byte and 20 MB.`)
        }

        setUploadStatus(`Preparing ${file.name}...`)

        const request = await agentRequest({
          operation: 'create_upload',
          filename: file.name,
          content_type: contentType,
          ...(activeWorkspaceId ? { workspace_id: activeWorkspaceId } : {})
        })

        if (!request.upload_url || !request.fields || !request.document_key || !request.workspace_id) {
          throw new Error('The backend did not return a valid upload request.')
        }

        activeWorkspaceId = request.workspace_id
        setPersonalWorkspaceId(activeWorkspaceId)

        const form = new FormData()
        Object.entries(request.fields).forEach(([key, value]) => form.append(key, value))
        form.append('file', file)

        setUploadStatus(`Uploading ${file.name}...`)

        const result = await fetch(request.upload_url, {
          method: 'POST',
          body: form
        })

        if (!result.ok) throw new Error(`S3 upload failed for ${file.name}: ${result.status}`)

        setFiles(old => [...old, {
          name: file.name,
          size: file.size,
          key: request.document_key,
          status: 'Uploaded · indexing...'
        }])

        setUploadStatus(`Indexing ${file.name}...`)

        try {
          const indexed = await agentRequest({
            operation: 'process_upload',
            document_key: request.document_key,
            workspace_id: activeWorkspaceId
          })

          if (!['indexed', 'already_indexed'].includes(indexed.status)) {
            throw new Error('The backend did not confirm indexing.')
          }

          setFiles(old => old.map(item =>
            item.key === request.document_key
              ? { ...item, status: `Indexed · ${indexed.chunk_count} chunks` }
              : item
          ))
        } catch (indexError) {
          setFiles(old => old.map(item =>
            item.key === request.document_key
              ? { ...item, status: 'Uploaded · indexing failed' }
              : item
          ))
          throw new Error(`${file.name} uploaded, but indexing failed: ${indexError.message}`)
        }
      }

      setUploadStatus('Upload and indexing complete. You can now ask questions about your documents.')
    } catch (err) {
      setError(err.message || 'Upload failed.')
      setUploadStatus('')
    } finally {
      setUploading(false)
    }
  }

  if (loading) return <div className="loading">Loading SignalX...</div>

  if (!user) {
    return (
      <main className="auth-screen">
        <div className="auth-card">
          <div className="brand">✦ SignalX</div>
          <p className="eyebrow">BUSINESS INTELLIGENCE, WITH EVIDENCE</p>
          <h1>Meet <span>SignalX.</span></h1>
          <p className="description">
            Ask questions across your business documents. Discover facts,
            inconsistencies and risks with evidence you can trace.
          </p>
          <button className="primary" onClick={signIn}>Continue with email ↗</button>
          <p className="auth-note">⬡ Secure sign-in powered by Amazon Cognito</p>
        </div>
        <footer>SIGNALX · INTELLIGENCE YOU CAN VERIFY</footer>
      </main>
    )
  }

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">✦ SignalX</div>
        <button className="new-chat" onClick={() => {
          setMessages([])
          setError('')
        }}>＋ New conversation</button>

        <p className="eyebrow">WORKSPACES</p>
        <button className={`nav ${workspace === 'personal' ? 'active' : ''}`}
          onClick={() => { setWorkspace('personal'); setError('') }}>
          ▤ My Documents
        </button>
        <button className={`nav ${workspace === 'sample' ? 'active' : ''}`}
          onClick={() => { setWorkspace('sample'); setError('') }}>
          ◈ Sample Workspace
        </button>

        <div className="sidebar-note">
          <b>⬡ Evidence first</b>
          <p>Answers should be traceable to source documents.</p>
        </div>

        <div className="user">
          <div className="avatar">{(user.email || 'U')[0].toUpperCase()}</div>
          <span>{user.email}</span>
          <button onClick={signOut} title="Sign out">↪</button>
        </div>
      </aside>

      <main className="chat">
        <header>
          <span className="online" />
          {workspace === 'personal' ? 'My Documents' : workspace === 'sample' ? 'Sample Workspace' : 'SignalX workspace'}
          <span className="secure">⬡ Secure session</span>
        </header>

        {!workspace ? (
          <section className="conversation">
            <div className="workspace-picker">
              <div className="welcome-icon">✦</div>
              <p className="eyebrow">YOUR DOCUMENT INTELLIGENCE WORKSPACE</p>
              <h1>Where should we <span>begin?</span></h1>
              <p className="description">Choose your own documents or explore the SignalX sample corpus.</p>
              <div className="workspace-cards">
                <button onClick={() => setWorkspace('personal')}>
                  <span className="workspace-symbol">▤</span>
                  <strong>My Documents</strong>
                  <small>Upload your PDF, DOCX and XLSX files and build a private workspace.</small>
                  <b>Open workspace ↗</b>
                </button>
                <button onClick={() => setWorkspace('sample')}>
                  <span className="workspace-symbol">◈</span>
                  <strong>Explore Sample Workspace</strong>
                  <small>Explore the preloaded SignalX business-document dataset.</small>
                  <b>Open sample ↗</b>
                </button>
              </div>
            </div>
          </section>
        ) : workspace === 'personal' ? (
          <section className="conversation">
            <div className="documents-panel">
              <p className="eyebrow">PRIVATE WORKSPACE</p>
              <h1>Your documents. <span>Your evidence.</span></h1>
              <p className="description">
                Upload business documents to your private workspace. Files are stored under your signed-in account.
              </p>

              <div className="upload-card">
                <div className="upload-symbol">⇧</div>
                <h2>Upload documents</h2>
                <p>PDF, DOCX or XLSX · Maximum 20 MB per file</p>
                <input
                  ref={fileInput}
                  type="file"
                  accept=".pdf,.docx,.xlsx"
                  multiple
                  hidden
                  onChange={uploadFiles}
                />
                <button className="primary" disabled={uploading || !API}
                  onClick={() => fileInput.current?.click()}>
                  {uploading ? 'Uploading...' : '＋ Choose files'}
                </button>
                {!API && <p className="upload-warning">Backend URL is not configured.</p>}
                {uploadStatus && <p className="upload-status">{uploadStatus}</p>}
              </div>

              <div className="file-list">
                <h2>Workspace files <span>{files.length}</span></h2>
                {files.length === 0 ? (
                  <p className="empty-files">Your uploaded files will appear here.</p>
                ) : files.map((file, index) => (
                  <div className="file-row" key={file.key || index}>
                    <span className="file-icon">▤</span>
                    <div>
                      <strong>{file.name}</strong>
                      <small>{(file.size / 1024 / 1024).toFixed(2)} MB · {file.status}</small>
                    </div>
                  </div>
                ))}
              </div>

              <div className="personal-chat">
                <h2>Ask your documents</h2>
                {messages.length > 0 && (
                  <div className="messages">
                    {messages.map((item, index) => (
                      <article className="message" key={index}>
                        <div className="message-icon">{item.role === 'user' ? 'YOU' : '✦'}</div>
                        <div className="message-body">
                          <strong>{item.role === 'user' ? 'You' : 'SignalX'}</strong>
                          <p className="answer-content">{item.content.replace(/\*\*/g, "")}</p>
                          {item.sources?.length > 0 && (
                            <div className="evidence">
                              <b>Sources</b>
                              {item.sources.map((source, i) => (
                                <p key={i}>{typeof source === 'string' ? source : JSON.stringify(source)}</p>
                              ))}
                            </div>
                          )}
                        </div>
                      </article>
                    ))}
                                      {isThinking && (
                    <article className="message thinking-message">
                      <div className="message-icon">✦</div>
                      <div className="message-body">
                        <strong>SignalX</strong>
                        <p className="thinking-label">
                          {thinkingLabel}
                          <span className="thinking-dots"><i>.</i><i>.</i><i>.</i></span>
                        </p>
                        <small className="thinking-time">
                          Working on your request · {thinkingSeconds}s
                        </small>
                      </div>
                    </article>
                  )}
                  <div ref={bottom} />
                  </div>
                )}
                <form className="composer" onSubmit={event => {
                  event.preventDefault()
                  sendMessage()
                }}>
                  <input
                    value={input}
                    onChange={event => setInput(event.target.value)}
                    placeholder={personalWorkspaceId ? "Ask about your uploaded documents..." : "Upload and index a document to start chatting..."}
                    disabled={!personalWorkspaceId}
                  />
                  <button type="submit" disabled={isThinking || !input.trim() || !personalWorkspaceId}>➤</button>
                </form>
                <p className="disclaimer">Answers are grounded in your private documents. Verify important decisions against the originals.</p>
              </div>
            </div>
          </section>
        ) : (
          <>
            <section className="conversation">
              {messages.length === 0 ? (
                <div className="welcome">
                  <div className="welcome-icon">✦</div>
                  <p className="eyebrow">SAMPLE DOCUMENT INTELLIGENCE</p>
                  <h1>Let's find the <span>evidence.</span></h1>
                  <p className="description">
                    Ask questions about the preloaded business-document dataset.
                    SignalX is designed to surface facts, compare sources and flag risks.
                  </p>
                  <div className="suggestions">
                    {suggestions.map(item => (
                      <button key={item} onClick={() => sendMessage(item)}>
                        {item} <span>↗</span>
                      </button>
                    ))}
                  </div>
                </div>
              ) : (
                <div className="messages">
                  {messages.map((item, index) => (
                    <article className="message" key={index}>
                      <div className="message-icon">{item.role === 'user' ? 'YOU' : '✦'}</div>
                      <div className="message-body">
                        <strong>{item.role === 'user' ? 'You' : 'SignalX'}</strong>
                        <p className="answer-content">{item.content.replace(/\*\*/g, "")}</p>
                        {item.sources?.length > 0 && (
                          <div className="evidence">
                            <b>Sources</b>
                            {item.sources.map((source, i) => (
                              <p key={i}>{typeof source === 'string' ? source : JSON.stringify(source)}</p>
                            ))}
                          </div>
                        )}
                      </div>
                    </article>
                  ))}
                                    {isThinking && (
                    <article className="message thinking-message">
                      <div className="message-icon">✦</div>
                      <div className="message-body">
                        <strong>SignalX</strong>
                        <p className="thinking-label">
                          {thinkingLabel}
                          <span className="thinking-dots"><i>.</i><i>.</i><i>.</i></span>
                        </p>
                        <small className="thinking-time">
                          Working on your request · {thinkingSeconds}s
                        </small>
                      </div>
                    </article>
                  )}
                  <div ref={bottom} />
                </div>
              )}
            </section>

            {error && <div className="error">{error}</div>}
            <form className="composer" onSubmit={event => {
              event.preventDefault()
              sendMessage()
            }}>
              <input value={input} onChange={event => setInput(event.target.value)}
                placeholder="Ask SignalX about the sample documents..." />
              <button type="submit" disabled={isThinking || !input.trim()}>➤</button>
            </form>
            <p className="disclaimer">Verify important decisions against original documents.</p>
          </>
        )}

        {error && workspace === 'personal' && <div className="error">{error}</div>}
      </main>
    </div>
  )
}
