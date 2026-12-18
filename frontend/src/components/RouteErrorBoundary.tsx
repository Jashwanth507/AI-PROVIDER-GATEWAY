import { AlertTriangle, RefreshCw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";
import { Outlet, useLocation } from "react-router-dom";

import { Button } from "@/components/ui/button";

interface State {
  error: Error | null;
}

class Boundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Page crashed", error, info.componentStack);
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div
        role="alert"
        data-testid="page-error"
        className="mx-auto flex max-w-md flex-col items-center gap-3 rounded-lg border bg-card p-8 text-center"
      >
        <AlertTriangle className="h-8 w-8 text-destructive" aria-hidden />
        <h1 className="text-lg font-semibold">This page could not be displayed</h1>
        <p className="text-sm text-muted-foreground">
          Something unexpected went wrong while showing this page. Your data is safe. Reload to try again, or
          use the menu to open another page.
        </p>
        <Button onClick={() => window.location.reload()}>
          <RefreshCw className="h-4 w-4" /> Reload page
        </Button>
      </div>
    );
  }
}

/** Renders the matched child route and contains crashes to that page, resetting on navigation. */
export function SafeOutlet() {
  const location = useLocation();
  return (
    <Boundary key={location.pathname}>
      <Outlet />
    </Boundary>
  );
}
