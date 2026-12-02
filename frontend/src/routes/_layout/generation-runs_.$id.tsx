import { useQuery } from "@tanstack/react-query"
import { createFileRoute, Link } from "@tanstack/react-router"
import { ArrowLeft, Download, ExternalLink } from "lucide-react"

import { GenerationRunsService } from "~/client"
import { Button } from "~/components/ui/button"
import { Skeleton } from "~/components/ui/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "~/components/ui/table"
import { statusBadge } from "./generation-runs"

export const Route = createFileRoute("/_layout/generation-runs_/$id")({
  component: GenerationRunDetailPage,
  head: () => ({
    meta: [{ title: "LLM Generator Run - OntoUI" }],
  }),
})

interface TranscriptStep {
  index: number
  action: string
  reasoning?: string
  outcome: string
  llm_ms: number
}

function GenerationRunDetailPage() {
  const { id } = Route.useParams()
  const { data: run, isPending } = useQuery({
    queryKey: ["generation-runs", id],
    queryFn: async () =>
      (
        await GenerationRunsService.runsReadGenerationRun({
          path: { run_id: id },
        })
      ).data,
    refetchInterval: (query) =>
      query.state.data?.status === "running" ? 2000 : false,
  })

  if (isPending || run === undefined) {
    return (
      <div className="p-4 md:p-6 space-y-2">
        <Skeleton className="h-8 w-64" />
        <Skeleton className="h-32 w-full" />
      </div>
    )
  }

  // The report is the archived transcript (JSONB); while the run is still
  // working it is null and only steps/last_action tick.
  const report = run.report as {
    transcript?: { steps?: TranscriptStep[]; reason?: string }
  } | null
  const steps = report?.transcript?.steps ?? []

  const downloadProv = () => {
    const blob = new Blob([run.prov_ttl ?? ""], { type: "text/turtle" })
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement("a")
    anchor.href = url
    anchor.download = `generation-run-${run.id}.prov.ttl`
    anchor.click()
    URL.revokeObjectURL(url)
  }

  return (
    <div className="p-4 md:p-6 space-y-4">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Button asChild variant="ghost" size="icon">
            <Link to="/generation-runs" title="Back to runs">
              <ArrowLeft />
            </Link>
          </Button>
          <div>
            <h1 className="text-2xl font-semibold">
              {run.title || "Generation run"}
            </h1>
            <p className="font-mono text-xs text-muted-foreground">{run.id}</p>
          </div>
        </div>
        <div className="flex gap-2">
          {run.prov_ttl ? (
            <Button variant="outline" onClick={downloadProv}>
              <Download /> PROV
            </Button>
          ) : null}
          {run.app_model_id ? (
            <Button asChild>
              <Link to="/appmodels/$id" params={{ id: run.app_model_id }}>
                <ExternalLink /> Open model
              </Link>
            </Button>
          ) : null}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-x-8 gap-y-2 rounded-lg border p-4 text-sm md:grid-cols-4">
        <div>
          <p className="text-muted-foreground">Status</p>
          {statusBadge(run.status)}
        </div>
        <div>
          <p className="text-muted-foreground">Model</p>
          <p className="font-mono text-xs">{run.llm_model}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Schema / Guard</p>
          <p className="font-mono text-xs">
            {run.schema_mode} / {run.step_guard}
          </p>
        </div>
        <div>
          <p className="text-muted-foreground">Steps</p>
          <p>{run.steps}</p>
        </div>
        <div>
          <p className="text-muted-foreground">Started</p>
          <p>
            {run.started_at ? new Date(run.started_at).toLocaleString() : "—"}
          </p>
        </div>
        <div>
          <p className="text-muted-foreground">Finished</p>
          <p>
            {run.finished_at ? new Date(run.finished_at).toLocaleString() : "—"}
          </p>
        </div>
        <div className="col-span-2">
          <p className="text-muted-foreground">Outcome</p>
          <p className="text-xs">{run.outcome ?? "running…"}</p>
        </div>
      </div>

      <h2 className="text-lg font-semibold">Transcript</h2>
      {steps.length === 0 ? (
        <p className="text-sm text-muted-foreground">
          {run.status === "running"
            ? `The agent is working (${run.steps} steps so far${
                run.last_action ? `, last: ${run.last_action}` : ""
              }). The full transcript appears when the run finishes.`
            : "No transcript recorded."}
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-10">#</TableHead>
              <TableHead>Action</TableHead>
              <TableHead>Outcome</TableHead>
              <TableHead className="w-24 text-right">LLM ms</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {steps.map((step) => (
              <TableRow key={step.index}>
                <TableCell className="font-mono text-xs">
                  {step.index}
                </TableCell>
                <TableCell>
                  <p className="font-mono text-xs">{step.action}</p>
                  {step.reasoning ? (
                    <p className="text-xs text-muted-foreground">
                      {step.reasoning}
                    </p>
                  ) : null}
                </TableCell>
                <TableCell className="max-w-96">
                  <p className="truncate text-xs" title={step.outcome}>
                    {step.outcome}
                  </p>
                </TableCell>
                <TableCell className="text-right font-mono text-xs">
                  {step.llm_ms}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </div>
  )
}
