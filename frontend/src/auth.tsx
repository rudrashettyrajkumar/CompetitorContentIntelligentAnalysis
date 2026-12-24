import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api } from "./api";
import { useRun } from "./runContext";
import type { AuthState } from "./types";

interface AuthCtx {
  signedIn: boolean;
  signInAvailable: boolean;
  signIn: (token: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const Ctx = createContext<AuthCtx>({
  signedIn: false,
  signInAvailable: false,
  signIn: async () => {},
  signOut: async () => {},
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const { reloadRuns } = useRun();
  const [state, setState] = useState<AuthState>({ signed_in: false, sign_in_available: false });

  useEffect(() => {
    api
      .me()
      .then(setState)
      .catch(() => {});
  }, []);

  const value = useMemo<AuthCtx>(() => {
    // Which runs are visible depends on who is asking.
    const apply = (next: AuthState) => {
      setState(next);
      reloadRuns();
    };
    return {
      signedIn: state.signed_in,
      signInAvailable: state.sign_in_available,
      signIn: async (token) => apply(await api.login(token)),
      signOut: async () => apply(await api.logout()),
    };
    // reloadRuns only bumps a counter, so an older copy of it works just as well
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [state]);

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export const useAuth = () => useContext(Ctx);
