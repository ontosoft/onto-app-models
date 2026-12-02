import { zodResolver } from "@hookform/resolvers/zod"
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { Play } from "lucide-react"
import { useState } from "react"
import { useForm } from "react-hook-form"
import { z } from "zod"

import {
  type GenerationRunCreate,
  GenerationRunsService,
  ShapesService,
} from "~/client"
import { Button } from "~/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
  DialogTrigger,
} from "~/components/ui/dialog"
import {
  Form,
  FormControl,
  FormField,
  FormItem,
  FormLabel,
  FormMessage,
} from "~/components/ui/form"
import { Input } from "~/components/ui/input"
import { LoadingButton } from "~/components/ui/loading-button"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "~/components/ui/select"
import { Textarea } from "~/components/ui/textarea"
import useCustomToast from "~/hooks/useCustomToast"
import { handleError } from "~/utils"

// "none" stands for "no stored document selected" - the Select component
// cannot represent an empty string value.
const NONE = "none"

const formSchema = z
  .object({
    title: z.string().optional(),
    llm_model: z.string().min(1, { message: "Model is required" }),
    schema_mode: z.enum(["masked", "dynamic", "static"]),
    shapes_id: z.string(),
    shapes_ttl: z.string(),
  })
  .refine(
    (data) => data.shapes_id !== NONE || data.shapes_ttl.trim().length > 0,
    {
      message: "Pick a shapes document or paste SHACL Turtle",
      path: ["shapes_ttl"],
    },
  )

type FormData = z.infer<typeof formSchema>

const StartRunDialog = () => {
  const [isOpen, setIsOpen] = useState(false)
  const queryClient = useQueryClient()
  const { showSuccessToast } = useCustomToast()

  const { data: shapes } = useQuery({
    queryKey: ["shapes"],
    queryFn: async () =>
      (
        await ShapesService.readShapesDocuments({
          query: { skip: 0, limit: 100 },
        })
      ).data,
    enabled: isOpen,
  })

  const form = useForm<FormData>({
    resolver: zodResolver(formSchema),
    mode: "onBlur",
    defaultValues: {
      title: "",
      llm_model: "qwen2.5:7b-instruct",
      schema_mode: "masked",
      shapes_id: NONE,
      shapes_ttl: "",
    },
  })

  const mutation = useMutation({
    mutationFn: (data: GenerationRunCreate) =>
      GenerationRunsService.runsStartGenerationRun({ body: data }),
    onSuccess: () => {
      showSuccessToast("Generation run started")
      form.reset()
      setIsOpen(false)
      queryClient.invalidateQueries({ queryKey: ["generation-runs"] })
    },
    onError: handleError,
  })

  const onSubmit = (data: FormData) =>
    mutation.mutate({
      title: data.title || null,
      llm_model: data.llm_model,
      schema_mode: data.schema_mode,
      shapes_id: data.shapes_id === NONE ? null : data.shapes_id,
      shapes_ttl: data.shapes_id === NONE ? data.shapes_ttl : null,
    })

  return (
    <Dialog open={isOpen} onOpenChange={setIsOpen}>
      <DialogTrigger asChild>
        <Button>
          <Play /> Start run
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>Start a generation run</DialogTitle>
          <DialogDescription>
            The design agent improves a deterministic draft of your shapes; a
            confirmed result is stored as an app model. Progress appears live in
            the runs table.
          </DialogDescription>
        </DialogHeader>
        <Form {...form}>
          <form onSubmit={form.handleSubmit(onSubmit)} className="space-y-4">
            <FormField
              control={form.control}
              name="title"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Title (for the stored model)</FormLabel>
                  <FormControl>
                    <Input placeholder="My agentic design" {...field} />
                  </FormControl>
                  <FormMessage />
                </FormItem>
              )}
            />
            <div className="grid grid-cols-2 gap-4">
              <FormField
                control={form.control}
                name="llm_model"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>LLM model</FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value="qwen2.5:7b-instruct">
                          qwen2.5:7b-instruct
                        </SelectItem>
                        <SelectItem value="qwen2.5:14b-instruct">
                          qwen2.5:14b-instruct
                        </SelectItem>
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
              <FormField
                control={form.control}
                name="schema_mode"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>Action schema</FormLabel>
                    <Select onValueChange={field.onChange} value={field.value}>
                      <FormControl>
                        <SelectTrigger className="w-full">
                          <SelectValue />
                        </SelectTrigger>
                      </FormControl>
                      <SelectContent>
                        <SelectItem value="masked">masked (menu)</SelectItem>
                        <SelectItem value="dynamic">dynamic (enums)</SelectItem>
                        <SelectItem value="static">
                          static (baseline)
                        </SelectItem>
                      </SelectContent>
                    </Select>
                    <FormMessage />
                  </FormItem>
                )}
              />
            </div>
            <FormField
              control={form.control}
              name="shapes_id"
              render={({ field }) => (
                <FormItem>
                  <FormLabel>Shapes document</FormLabel>
                  <Select onValueChange={field.onChange} value={field.value}>
                    <FormControl>
                      <SelectTrigger className="w-full">
                        <SelectValue />
                      </SelectTrigger>
                    </FormControl>
                    <SelectContent>
                      <SelectItem value={NONE}>
                        — paste Turtle below —
                      </SelectItem>
                      {(shapes?.data ?? []).map((doc) => (
                        <SelectItem key={doc.id} value={doc.id}>
                          {doc.name}
                        </SelectItem>
                      ))}
                    </SelectContent>
                  </Select>
                  <FormMessage />
                </FormItem>
              )}
            />
            {form.watch("shapes_id") === NONE && (
              <FormField
                control={form.control}
                name="shapes_ttl"
                render={({ field }) => (
                  <FormItem>
                    <FormLabel>SHACL shapes (Turtle)</FormLabel>
                    <FormControl>
                      <Textarea
                        className="min-h-32 font-mono text-xs"
                        placeholder="@prefix sh: <http://www.w3.org/ns/shacl#> . ..."
                        {...field}
                      />
                    </FormControl>
                    <FormMessage />
                  </FormItem>
                )}
              />
            )}
            <DialogFooter>
              <DialogClose asChild>
                <Button variant="outline" type="button">
                  Cancel
                </Button>
              </DialogClose>
              <LoadingButton type="submit" loading={mutation.isPending}>
                Start
              </LoadingButton>
            </DialogFooter>
          </form>
        </Form>
      </DialogContent>
    </Dialog>
  )
}

export default StartRunDialog
