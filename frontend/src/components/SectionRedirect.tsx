import { Navigate } from "react-router-dom";

/** Send a friendly URL such as /pricing to the matching landing-page section. */
export function SectionRedirect({ section }: { section: string }) {
  return <Navigate to={`/#${section}`} replace />;
}
