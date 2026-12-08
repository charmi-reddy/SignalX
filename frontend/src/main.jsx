import React from 'react'
import ReactDOM from 'react-dom/client'
import { finishSignIn } from './auth'
import App from './App'
import './index.css'

async function start() {
  try {
    await finishSignIn()
  } catch (error) {
    console.error('Authentication callback error:', error)
  }

  ReactDOM.createRoot(document.getElementById('root')).render(
    <React.StrictMode>
      <App />
    </React.StrictMode>
  )
}

start()
