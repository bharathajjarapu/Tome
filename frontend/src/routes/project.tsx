import { lazy, Suspense } from "react"
import { ArrowLeft, Files, LogOut, MessageSquare, SquarePen } from "lucide-react"
import { Link, NavLink, Outlet, useParams } from "react-router"

import { useConversations, useProject } from "@/api/queries"
import { signout } from "@/api/token"
import { Brand } from "@/components/brand"
import { Failed, Loading } from "@/components/states"
import { Button } from "@/components/ui/button"
import {
  Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupLabel, SidebarHeader,
  SidebarInset, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarProvider, SidebarTrigger,
} from "@/components/ui/sidebar"

export const Chat = lazy(() => import("@/routes/chat"))

/** Keep documents and conversation history within the selected project. */
export function Project() {
  const { projectid = "" } = useParams()
  const project = useProject(projectid)
  const conversations = useConversations(projectid)
  const path = `/projects/${projectid}`

  if (project.isPending) return <Loading label="Loading project" />
  if (project.error)
    return (
      <div className="p-6">
        <Failed title="Project not found" failure={project.error} />
        <Button variant="link" render={<Link to="/" />}>Back to projects</Button>
      </div>
    )

  return (
    <SidebarProvider>
      <Sidebar>
        <SidebarHeader className="gap-5 px-4 pt-6">
          <Link className="w-fit rounded-lg px-2" to="/"><Brand /></Link>
          <SidebarMenu>
            <SidebarMenuItem>
              <SidebarMenuButton className="h-10 gap-3 rounded-xl px-3" render={<NavLink to={path} end />}>
                <SquarePen /> New chat
              </SidebarMenuButton>
            </SidebarMenuItem>
            <SidebarMenuItem>
              <SidebarMenuButton className="h-10 gap-3 rounded-xl px-3" render={<NavLink to={`${path}/documents`} />}>
                <Files /> Documents
              </SidebarMenuButton>
            </SidebarMenuItem>
          </SidebarMenu>
        </SidebarHeader>
        <SidebarContent>
          <SidebarGroup className="gap-2 px-4">
            <SidebarGroupLabel className="px-3 text-muted-foreground">Conversations</SidebarGroupLabel>
            {conversations.isPending && <Loading label="Loading" />}
            {conversations.error && <Failed title="History unavailable" failure={conversations.error} />}
            {!conversations.data?.length && conversations.isSuccess && (
              <p className="px-3 text-sm text-muted-foreground">No conversations yet</p>
            )}
            <SidebarMenu>
              {conversations.data?.map((conversation) => (
                <SidebarMenuItem key={conversation.id}>
                  <SidebarMenuButton className="h-9 gap-3 rounded-lg px-3"
                    render={<NavLink to={`${path}/c/${conversation.id}`} />}>
                    <MessageSquare className="text-muted-foreground" />
                    <span className="truncate">{conversation.title}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroup>
        </SidebarContent>
        <SidebarFooter className="p-4">
          <Button variant="ghost" className="justify-start gap-3 px-3" render={<Link to="/" />}>
            <ArrowLeft /> All projects
          </Button>
          <Button variant="ghost" className="justify-start gap-3 px-3 text-muted-foreground" onClick={signout}>
            <LogOut /> Sign out
          </Button>
        </SidebarFooter>
      </Sidebar>

      <SidebarInset className="h-dvh min-h-0 min-w-0">
        <header className="flex h-16 shrink-0 items-center gap-3 px-4 sm:px-6">
          <SidebarTrigger />
          <span className="truncate text-sm font-medium">{project.data.name}</span>
        </header>
        <Suspense fallback={<Loading label="Opening chat" />}>
          <Outlet />
        </Suspense>
      </SidebarInset>
    </SidebarProvider>
  )
}
