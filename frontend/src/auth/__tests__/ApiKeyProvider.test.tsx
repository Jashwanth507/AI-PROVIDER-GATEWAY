import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ApiKeyProvider, SESSION_KEY_STORAGE } from "@/auth/ApiKeyProvider";
import { useApiKey } from "@/auth/api-key-context";

const auth = vi.hoisted(() => ({ user: { id: "user-1" } as { id: string } | null, status: "authenticated" }));
vi.mock("@/auth/auth-context", () => ({ useAuth: () => auth }));

let setKey: (key: string) => void = () => undefined;
function Probe() {
  const { apiKey, setApiKey } = useApiKey();
  setKey = setApiKey;
  return <p>{apiKey ?? "none"}</p>;
}

function mount() {
  return render(
    <QueryClientProvider client={new QueryClient()}>
      <ApiKeyProvider>
        <Probe />
      </ApiKeyProvider>
    </QueryClientProvider>,
  );
}

describe("ApiKeyProvider", () => {
  beforeEach(() => {
    sessionStorage.clear();
    auth.user = { id: "user-1" };
    auth.status = "authenticated";
  });

  it("keeps the playground key across a reload for the same user", () => {
    const first = mount();
    act(() => setKey("aig_live_abc"));
    expect(screen.getByText("aig_live_abc")).toBeInTheDocument();
    first.unmount();

    mount();
    expect(screen.getByText("aig_live_abc")).toBeInTheDocument();
  });

  it("never hands one user's key to another user", () => {
    sessionStorage.setItem(SESSION_KEY_STORAGE, JSON.stringify({ userId: "user-2", key: "aig_live_other" }));
    mount();
    expect(screen.getByText("none")).toBeInTheDocument();
  });
});
