import { useRef, useState, type FormEvent } from "react";
import { useAuth } from "../auth";

export function SignInControl() {
  const { signedIn, signInAvailable, signIn, signOut } = useAuth();
  const dialog = useRef<HTMLDialogElement>(null);
  const [token, setToken] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (signedIn) {
    return (
      <button className="btn-ghost !px-3 !py-2 text-xs" onClick={() => signOut().catch(() => {})}>
        Sign out
      </button>
    );
  }
  if (!signInAvailable) return null;

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(token);
      dialog.current?.close();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button className="btn-ghost !px-3 !py-2 text-xs" onClick={() => dialog.current?.showModal()}>
        Sign in
      </button>
      <dialog
        ref={dialog}
        aria-labelledby="sign-in-title"
        className="m-auto rounded-2xl border border-line bg-surface p-5 w-[min(24rem,92vw)] text-ink backdrop:bg-black/60"
        onClose={() => {
          setToken("");
          setError(null);
        }}
      >
        <form onSubmit={submit} className="space-y-3">
          <h2 id="sign-in-title" className="text-sm font-semibold">
            Administrator sign-in
          </h2>
          <label className="block text-xs text-muted">
            Admin token
            <input
              className="field mt-1"
              type="password"
              autoComplete="current-password"
              required
              autoFocus
              value={token}
              onChange={(e) => setToken(e.target.value)}
            />
          </label>
          {error && (
            <p className="text-xs text-bad" role="alert">
              {error}
            </p>
          )}
          <div className="flex justify-end gap-2">
            <button type="button" className="btn-ghost" onClick={() => dialog.current?.close()}>
              Cancel
            </button>
            <button className="btn-primary" disabled={busy}>
              Sign in
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
