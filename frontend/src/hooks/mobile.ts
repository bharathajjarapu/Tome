import { useSyncExternalStore } from "react"

const mobile = matchMedia("(width < 768px)")

function subscribe(change: () => void) {
  mobile.addEventListener("change", change)
  return () => mobile.removeEventListener("change", change)
}

export function useIsMobile() {
  return useSyncExternalStore(subscribe, () => mobile.matches)
}
