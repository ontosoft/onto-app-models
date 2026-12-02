import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { ExternalLink, ListTree } from "lucide-react"

import { type GenerationRunPublic, GenerationRunsService } from "~/client"
import { DataTable } from "~/components/Common/DataTable"
import StartRunDialog from "~/components/GenerationRuns/StartRunDialog"
import { Badge } from "~/components/ui/badge"
import { Button } from "~/components/ui/button"
import { Skeleton } from "~/components/ui/skeleton"

export const Route = createFileRoute("/_layout/generation-runs")({
  component: GenerationRunsPage,
  head: () => ({
    meta: [{ title: "Generation Runs - OntoUI" }],
  }),
})

export function statusBadge(status?: string) {
  switch (status) {
    case "running":
      return (
        <Badge variant="secondary" className="animate-pulse">
          running
        </Badge>
      )
    case "confirmed":
      return <Badge>confirmed</Badge>
    default:
      return <Badge variant="destructive">{status ?? "unknown"}</Badge>
  }
}

const columns: ColumnDef<GenerationRunPublic>[] = [
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => statusBadge(row.original.status),
  },
  {
    accessorKey: "title",
    header: "Title",
    cell: ({ row }) => row.original.title || "—",
  },
  {
    accessorKey: "llm_model",
    header: "Model / Schema",
    cell: ({ row }) => (
      <span className="font-mono text-xs">
        {row.original.llm_model} · {row.original.schema_mode}
      </span>
    ),
  },
  {
    accessorKey: "steps",
    header: "Progress",
    cell: ({ row }) => (
      <div className="max-w-64">
        <span className="font-mono text-xs">{row.original.steps} steps</span>
        {row.original.last_action ? (
          <p className="truncate text-xs text-muted-foreground">
            {row.original.last_action}
          </p>
        ) : null}
      </div>
    ),
  },
  {
    accessorKey: "started_at",
    header: "Started",
    cell: ({ row }) =>
      row.original.started_at
        ? new Date(row.original.started_at).toLocaleString()
        : "—",
  },
  {
    id: "links",
    header: () => <span className="sr-only">Links</span>,
    cell: ({ row }) => (
      <div className="flex gap-1 justify-end">
        <Button asChild variant="ghost" size="sm">
          <Link
            to="/generation-runs/$id"
            params={{ id: row.original.id }}
            title="Transcript"
          >
            <ListTree /> Transcript
          </Link>
        </Button>
        {row.original.app_model_id ? (
          <Button asChild variant="ghost" size="sm">
            <Link
              to="/appmodels/$id"
              params={{ id: row.original.app_model_id }}
              title="Open the stored app model"
            >
              <ExternalLink /> Model
            </Link>
          </Button>
        ) : null}
      </div>
    ),
  },
]

function GenerationRunsPage() {
  const { data: runs, isPending } = useQuery({
    queryKey: ["generation-runs"],
    queryFn: async () =>
      (
        await GenerationRunsService.runsListGenerationRuns({
          query: { skip: 0, limit: 100 },
        })
      ).data,
    // Live monitoring: poll while any run is still working, rest otherwise.
    refetchInterval: (query) =>
      query.state.data?.data.some((run) => run.status === "running")
        ? 2000
        : false,
  })

  return (
    <div className="p-4 md:p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-semibold">Generation runs</h1>
          <p className="text-sm text-muted-foreground">
            Agentic model designs: conditions, live progress and results.
          </p>
        </div>
        <StartRunDialog />
      </div>
      {isPending || runs === undefined ? (
        <div className="space-y-2">
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
          <Skeleton className="h-8 w-full" />
        </div>
      ) : runs.data.length === 0 ? (
        <p className="py-12 text-center text-muted-foreground">
          No runs yet — start one to watch the agent design a model.
        </p>
      ) : (
        <DataTable columns={columns} data={runs.data} />
      )}
    </div>
  )
}
