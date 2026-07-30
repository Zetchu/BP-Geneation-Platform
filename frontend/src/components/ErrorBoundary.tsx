import { Component, type ErrorInfo, type ReactNode } from 'react';
import { RefreshCw } from 'lucide-react';

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Unhandled render error:', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-bg-subtle p-8">
          <div className="text-center max-w-sm">
            <h1
              className="text-ink m-0"
              style={{ fontSize: 20, fontWeight: 500, marginBottom: 8 }}
            >
              Something went wrong
            </h1>
            <p
              className="text-ink-muted m-0"
              style={{ fontSize: 13, marginBottom: 20 }}
            >
              The page hit an unexpected error. Reloading usually fixes it.
            </p>
            <button
              onClick={() => window.location.reload()}
              className="inline-flex items-center gap-2 rounded-md bg-ink text-bg font-medium hover:opacity-90 transition-opacity"
              style={{ height: 36, padding: '0 16px', fontSize: 13 }}
            >
              <RefreshCw className="w-3.5 h-3.5" />
              Reload
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
