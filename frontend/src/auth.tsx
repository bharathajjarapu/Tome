import { useSyncExternalStore } from "react"
import { Navigate, Outlet } from "react-router"

import { gettoken, subscribe } from "@/api/token"

export function RequireAuth() {
  const token = useSyncExternalStore(subscribe, gettoken, gettoken)
  return token ? <Outlet /> : <Navigate to="/login" replace />
}
