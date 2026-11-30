import { Component, type ErrorInfo, type ReactNode } from 'react'

interface Props {
  children: ReactNode
}

interface State {
  hasError: boolean
  message: string
}

export default class ErrorBoundary extends Component<Props, State> {
  state: State = { hasError: false, message: '' }

  static getDerivedStateFromError(error: Error): State {
    return { hasError: true, message: error.message || 'Unexpected rendering error.' }
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('IncidentIQ UI error:', error, info)
  }

  render() {
    if (!this.state.hasError) return this.props.children
    return (
      <div className="iq-main">
        <div className="iq-card iq-card-pad" role="alert">
          <h2 className="iq-page-title">Something went wrong</h2>
          <p className="iq-page-sub" style={{ marginBottom: 14 }}>
            {this.state.message}
          </p>
          <button
            type="button"
            className="iq-btn iq-btn-primary"
            onClick={() => {
              this.setState({ hasError: false, message: '' })
              window.location.assign('/')
            }}
          >
            Reload Incidents
          </button>
        </div>
      </div>
    )
  }
}
