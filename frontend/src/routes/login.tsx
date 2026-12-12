import { useState } from "react"
import { ArrowRight, Eye, EyeOff } from "lucide-react"
import { useNavigate } from "react-router"

import { post, type Schemas } from "@/api/client"
import { settoken } from "@/api/token"
import { Brand } from "@/components/brand"
import { Failed } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Spinner } from "@/components/ui/spinner"

/** Sign in or create a workspace with the same credentials. */
export function Login() {
  const navigate = useNavigate()
  const [registering, setRegistering] = useState(false)
  const [visible, setVisible] = useState(false)
  const [busy, setBusy] = useState(false)
  const [failure, setFailure] = useState<Error>()

  /** Keep passwords out of React state. */
  async function submit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (busy) return
    setBusy(true)
    setFailure(undefined)
    try {
      const credentials = Object.fromEntries(new FormData(event.currentTarget))
      if (registering) await post<Schemas["UserOut"]>("/auth/register", credentials)
      const token = await post<Schemas["TokenOut"]>("/auth/login", credentials)
      settoken(token.access_token)
      navigate("/", { replace: true })
    } catch (error) {
      setFailure(error instanceof Error ? error : new Error("Cannot reach the server"))
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="grid min-h-svh gap-6 p-4 md:grid-cols-2 md:p-5">
      <section className="relative flex flex-col justify-center px-3 py-4 sm:px-8 md:py-24">
        <header className="absolute top-3 left-3 sm:left-8 sm:top-6"><Brand /></header>
        <div className="mx-auto w-full max-w-[360px] py-16 md:py-0">
          <h1 className="font-heading text-[2.65rem] leading-tight font-medium tracking-tight">
            {registering ? "Create an account" : "Welcome back"}
          </h1>
          <p className="mt-1 text-[15px] text-muted-foreground">
            {registering ? "Start a workspace for your documents." : "Sign in to your Tome workspace."}
          </p>
          <form className="mt-9 flex flex-col gap-5" onSubmit={submit}>
            <div className="grid gap-2">
              <Label htmlFor="email">Email</Label>
              <Input id="email" name="email" type="email" placeholder="you@example.com" required autoComplete="email" />
            </div>
            <div className="grid gap-2">
              <Label htmlFor="password">Password</Label>
              <div className="relative">
                <Input
                  id="password" name="password" type={visible ? "text" : "password"}
                  required minLength={8} className="pr-12"
                  placeholder={registering ? "At least 8 characters" : "Enter your password"}
                  autoComplete={registering ? "new-password" : "current-password"}
                />
                <Button
                  type="button" size="icon" variant="ghost"
                  className="absolute top-1.5 right-1.5 text-muted-foreground"
                  aria-label={visible ? "Hide password" : "Show password"}
                  onClick={() => setVisible(!visible)}
                >
                  {visible ? <EyeOff /> : <Eye />}
                </Button>
              </div>
            </div>
            {failure && <Failed title={registering ? "Could not create account" : "Could not sign in"} failure={failure} />}
            <Button type="submit" disabled={busy} className="mt-1 h-11 rounded-xl">
              {registering ? "Create account" : "Sign in"}
              {busy ? <Spinner /> : <ArrowRight />}
            </Button>
          </form>
          <p className="mt-6 text-center text-sm text-muted-foreground">
            {registering ? "Already have an account?" : "New to Tome?"}{" "}
            <Button
              variant="link" className="h-auto p-0 font-semibold" disabled={busy}
              onClick={() => {
                setRegistering(!registering)
                setVisible(false)
                setFailure(undefined)
              }}
            >
              {registering ? "Sign in" : "Create an account"}
            </Button>
          </p>
        </div>
      </section>
      <div aria-hidden className="relative hidden overflow-hidden rounded-3xl md:block">
        <img src="/lake.webp" alt="" className="absolute inset-0 size-full object-cover dark:brightness-75" />
      </div>
    </main>
  )
}
