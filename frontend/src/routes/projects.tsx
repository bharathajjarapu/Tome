import { useState } from "react"
import { ArrowUpRight, Folder, LogOut, Plus, Search } from "lucide-react"
import { Link, useNavigate } from "react-router"

import { useCreateProject, useProjects } from "@/api/queries"
import { signout } from "@/api/token"
import { Brand } from "@/components/brand"
import { Failed, Loading } from "@/components/states"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"

/** Find a project or open a new one. */
export function Projects() {
  const projects = useProjects()
  const create = useCreateProject()
  const navigate = useNavigate()
  const [name, setName] = useState("")
  const [query, setQuery] = useState("")
  const list = projects.data ?? []
  const visible = list.filter((item) => item.name.toLowerCase().includes(query.trim().toLowerCase()))

  function submit(event: React.FormEvent) {
    event.preventDefault()
    if (!name.trim() || create.isPending) return
    create.mutate(name.trim(), {
      onSuccess: (project) => navigate(`/projects/${project.id}`),
    })
  }

  return (
    <main className="mx-auto w-full max-w-5xl px-5 pb-16 sm:px-10">
      <header className="flex items-center justify-between py-7">
        <Brand />
        <Button variant="ghost" className="text-muted-foreground" onClick={signout}>
          <LogOut /> Sign out
        </Button>
      </header>
      <div className="relative mb-9 h-36 overflow-hidden rounded-3xl sm:h-48">
        <img className="size-full object-cover object-[50%_24%] dark:brightness-75" src="/lake.webp" alt="" />
      </div>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <h1 className="font-heading text-4xl font-medium tracking-tight">Projects</h1>
        {list.length > 4 && (
          <div className="relative">
            <Search className="absolute top-2.5 left-3 size-4 text-muted-foreground" />
            <Input type="search" aria-label="Search projects" placeholder="Search projects" className="h-9 pl-9"
              value={query} onChange={(event) => setQuery(event.target.value)} />
          </div>
        )}
      </div>
      <form className="mb-6 flex gap-2" onSubmit={submit}>
        <Input aria-label="New project name" placeholder="New project name" maxLength={200}
          value={name} onChange={(event) => setName(event.target.value)} />
        <Button type="submit" className="h-11 rounded-xl" disabled={!name.trim() || create.isPending}>
          <Plus /> Create
        </Button>
      </form>
      {create.error && <Failed title="Could not create the project" failure={create.error} />}
      {projects.isPending && <Loading label="Loading projects" />}
      {projects.error && <Failed title="Could not load projects" failure={projects.error} />}
      {projects.data && !visible.length && (
        <p className="text-sm text-muted-foreground">
          {list.length ? "No matching projects." : "Name your first project to start adding documents."}
        </p>
      )}
      <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {visible.map((project) => (
          <li key={project.id} className="min-w-0">
            <Link to={`/projects/${project.id}`}
              className="group flex items-center gap-3 rounded-2xl bg-muted/65 p-5 transition-colors hover:bg-accent">
              <Folder className="size-5 shrink-0 fill-primary/10 text-primary" />
              <span className="truncate font-medium">{project.name}</span>
              <ArrowUpRight className="ml-auto size-4 shrink-0 text-muted-foreground transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" />
            </Link>
          </li>
        ))}
      </ul>
    </main>
  )
}
