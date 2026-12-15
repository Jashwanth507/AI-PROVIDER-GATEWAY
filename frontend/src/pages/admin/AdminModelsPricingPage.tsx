import { AlertCircle, Boxes, IndianRupee, Pencil, Plus, RefreshCw } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";

import { mapApiError } from "@/api/errors";
import {
  useAdminModels,
  useAdminProviders,
  useConfigurePrice,
  useCreateAdminModel,
  usePricingReadiness,
  useUpdateAdminModel,
  type AdminModel,
} from "@/hooks/admin";
import { formatCount } from "@/lib/money";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";

type DialogState =
  | { type: "create" }
  | { type: "edit"; model: AdminModel }
  | { type: "price"; model: AdminModel }
  | null;

function unitPrice(value: string | null | undefined): string {
  if (value === null || value === undefined) return "—";
  return `₹${value.includes(".") ? value.replace(/0+$/, "").replace(/\.$/, "") : value}`;
}

export function AdminModelsPricingPage() {
  const models = useAdminModels();
  const providers = useAdminProviders();
  const readiness = usePricingReadiness();
  const updateModel = useUpdateAdminModel();
  const createModel = useCreateAdminModel();
  const configurePrice = useConfigurePrice();
  const [dialog, setDialog] = useState<DialogState>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [flags, setFlags] = useState({ streaming: true, active: true, capabilities: "chat, streaming" });

  const open = (state: DialogState, values: Record<string, string> = {}) => {
    setForm(values);
    setDialog(state);
  };

  const notifyError = (error: unknown) => {
    const mapped = mapApiError(error);
    toast.error(mapped.title, { description: mapped.message });
  };

  const toggleActive = async (model: AdminModel) => {
    try {
      await updateModel.mutateAsync({ modelId: model.id, payload: { is_active: !model.is_active } });
      toast.success(model.is_active ? "Model disabled" : "Model enabled");
    } catch (error) {
      notifyError(error);
    }
  };

  const submitCreate = async () => {
    try {
      await createModel.mutateAsync({
        provider_id: form.provider_id,
        model_name: form.model_name,
        display_name: form.display_name || form.model_name,
        capabilities: flags.capabilities.split(",").map((value) => value.trim()).filter(Boolean),
        supports_streaming: flags.streaming,
        is_active: flags.active,
      });
      toast.success("Model created");
      setDialog(null);
    } catch (error) {
      notifyError(error);
    }
  };

  const submitEdit = async () => {
    if (dialog?.type !== "edit") return;
    try {
      await updateModel.mutateAsync({
        modelId: dialog.model.id,
        payload: {
          display_name: form.display_name || null,
          context_window: form.context_window ? Number(form.context_window) : null,
          max_output_tokens: form.max_output_tokens ? Number(form.max_output_tokens) : null,
          supports_streaming: flags.streaming,
          is_active: flags.active,
        },
      });
      toast.success("Model updated");
      setDialog(null);
    } catch (error) {
      notifyError(error);
    }
  };

  const submitPrice = async () => {
    if (dialog?.type !== "price") return;
    try {
      await configurePrice.mutateAsync({
        model_id: dialog.model.id,
        input_price_per_million: form.input_price,
        output_price_per_million: form.output_price,
        currency: "INR",
        provider_input_cost_per_million: form.provider_input || null,
        provider_output_cost_per_million: form.provider_output || null,
      });
      toast.success("Price version activated");
      setDialog(null);
    } catch (error) {
      notifyError(error);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Models & Pricing</h1>
          <p className="text-sm text-muted-foreground">Enable/disable models and activate price versions.</p>
        </div>
        <Button onClick={() => open({ type: "create" })}>
          <Plus className="h-4 w-4" /> Add model
        </Button>
      </div>

      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="flex items-center gap-2 text-base">
            <IndianRupee className="h-4 w-4" aria-hidden /> Pricing readiness
          </CardTitle>
          <CardDescription>Models without an active price are excluded from cheapest routing.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          {readiness.isPending ? (
            <Skeleton className="h-6 w-40" />
          ) : readiness.isError ? (
            <p className="text-destructive">Could not load readiness.</p>
          ) : (
            <>
              <p className="font-medium tabular-nums">
                {formatCount(readiness.data?.models_ready)} / {formatCount(readiness.data?.models_total)} ready
              </p>
              <div className="flex flex-wrap gap-1.5">
                {(readiness.data?.models ?? [])
                  .filter((row) => !row.ready)
                  .slice(0, 6)
                  .map((row, index) => (
                    <Badge key={index} variant="warning" title={(row.issues ?? []).join(", ")}>
                      {row.model_name}
                    </Badge>
                  ))}
              </div>
            </>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2 text-base">
            <Boxes className="h-4 w-4" aria-hidden /> Catalogue
          </CardTitle>
          <CardDescription>Provider enable/disable is not exposed by the API yet (models only).</CardDescription>
        </CardHeader>
        <CardContent>
          {models.isPending ? (
            <Skeleton className="h-40 w-full" />
          ) : models.isError ? (
            <div className="flex flex-col items-start gap-2 text-sm text-destructive">
              <span className="flex items-center gap-2">
                <AlertCircle className="h-4 w-4" aria-hidden /> Could not load models.
              </span>
              <Button variant="outline" size="sm" onClick={() => models.refetch()}>
                <RefreshCw className="h-3 w-3" /> Retry
              </Button>
            </div>
          ) : (models.data?.length ?? 0) === 0 ? (
            <p className="text-sm text-muted-foreground">No models. Sync providers or add one manually.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead>
                  <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
                    <th className="py-2 pr-4 font-medium">Model</th>
                    <th className="hidden py-2 pr-4 font-medium md:table-cell">Provider</th>
                    <th className="py-2 pr-4 font-medium">In / Out per 1M</th>
                    <th className="py-2 pr-4 font-medium">Stream</th>
                    <th className="py-2 pr-4 font-medium">Active</th>
                    <th className="py-2" />
                  </tr>
                </thead>
                <tbody>
                  {models.data?.map((model) => (
                    <tr key={model.id} className="border-b last:border-0">
                      <td className="py-2 pr-4">
                        <div className="font-medium">{model.display_name}</div>
                        <div className="font-mono text-xs text-muted-foreground">{model.model_name}</div>
                      </td>
                      <td className="hidden py-2 pr-4 text-xs md:table-cell">{model.provider_name}</td>
                      <td className="py-2 pr-4 text-xs tabular-nums">
                        {unitPrice(model.input_price)} / {unitPrice(model.output_price)}
                      </td>
                      <td className="py-2 pr-4">
                        {model.supports_streaming ? <Badge variant="secondary">yes</Badge> : <Badge variant="outline">no</Badge>}
                      </td>
                      <td className="py-2 pr-4">
                        <button
                          onClick={() => toggleActive(model)}
                          className="focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring"
                          aria-label={`${model.is_active ? "Disable" : "Enable"} ${model.model_name}`}
                        >
                          <Badge variant={model.is_active ? "success" : "outline"}>{model.is_active ? "active" : "disabled"}</Badge>
                        </button>
                      </td>
                      <td className="py-2 text-right">
                        <div className="flex justify-end gap-1">
                          <Button
                            variant="ghost"
                            size="sm"
                            onClick={() => {
                              setFlags({ streaming: model.supports_streaming, active: model.is_active, capabilities: (model.capabilities ?? []).join(", ") });
                              open({ type: "edit", model }, {
                                display_name: model.display_name,
                                context_window: model.context_window ? String(model.context_window) : "",
                                max_output_tokens: model.max_output_tokens ? String(model.max_output_tokens) : "",
                              });
                            }}
                          >
                            <Pencil className="h-3.5 w-3.5" /> Edit
                          </Button>
                          <Button variant="outline" size="sm" onClick={() => open({ type: "price", model })}>
                            <IndianRupee className="h-3.5 w-3.5" /> Price
                          </Button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </CardContent>
      </Card>

      {/* Create */}
      <Dialog open={dialog?.type === "create"} onOpenChange={(isOpen) => !isOpen && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Add model</DialogTitle>
            <DialogDescription>Registers a catalogue entry. Prices are set separately.</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="cm-provider">Provider</Label>
              <select
                id="cm-provider"
                className="flex h-9 w-full rounded-md border border-input bg-transparent px-3 text-sm"
                value={form.provider_id ?? ""}
                onChange={(event) => setForm({ ...form, provider_id: event.target.value })}
              >
                <option value="">Select a provider…</option>
                {(providers.data ?? []).map((provider) => (
                  <option key={provider.id} value={provider.id}>
                    {provider.name} ({provider.provider_type})
                  </option>
                ))}
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="cm-name">Model name (provider id)</Label>
              <Input id="cm-name" placeholder="tb-gemini-3-6-flash" value={form.model_name ?? ""} onChange={(event) => setForm({ ...form, model_name: event.target.value })} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="cm-display">Display name</Label>
              <Input id="cm-display" placeholder="Gemini 3.6 Flash" value={form.display_name ?? ""} onChange={(event) => setForm({ ...form, display_name: event.target.value })} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="cm-caps">Capabilities (comma separated)</Label>
              <Input id="cm-caps" value={flags.capabilities} onChange={(event) => setFlags({ ...flags, capabilities: event.target.value })} />
            </div>
            <div className="flex gap-4 text-sm">
              <label className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 accent-primary" checked={flags.streaming} onChange={(event) => setFlags({ ...flags, streaming: event.target.checked })} /> Streaming
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 accent-primary" checked={flags.active} onChange={(event) => setFlags({ ...flags, active: event.target.checked })} /> Active
              </label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
            <Button onClick={submitCreate} disabled={!form.provider_id || !form.model_name || createModel.isPending}>
              {createModel.isPending ? "Creating…" : "Create model"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Edit */}
      <Dialog open={dialog?.type === "edit"} onOpenChange={(isOpen) => !isOpen && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Edit model</DialogTitle>
            <DialogDescription>{dialog?.type === "edit" ? dialog.model.model_name : ""}</DialogDescription>
          </DialogHeader>
          <div className="space-y-3">
            <div className="space-y-2">
              <Label htmlFor="em-display">Display name</Label>
              <Input id="em-display" value={form.display_name ?? ""} onChange={(event) => setForm({ ...form, display_name: event.target.value })} />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div className="space-y-2">
                <Label htmlFor="em-context">Context window</Label>
                <Input id="em-context" type="number" value={form.context_window ?? ""} onChange={(event) => setForm({ ...form, context_window: event.target.value })} />
              </div>
              <div className="space-y-2">
                <Label htmlFor="em-max">Max output tokens</Label>
                <Input id="em-max" type="number" value={form.max_output_tokens ?? ""} onChange={(event) => setForm({ ...form, max_output_tokens: event.target.value })} />
              </div>
            </div>
            <div className="flex gap-4 text-sm">
              <label className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 accent-primary" checked={flags.streaming} onChange={(event) => setFlags({ ...flags, streaming: event.target.checked })} /> Streaming
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" className="h-4 w-4 accent-primary" checked={flags.active} onChange={(event) => setFlags({ ...flags, active: event.target.checked })} /> Active
              </label>
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
            <Button onClick={submitEdit} disabled={updateModel.isPending}>{updateModel.isPending ? "Saving…" : "Save changes"}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      {/* Price */}
      <Dialog open={dialog?.type === "price"} onOpenChange={(isOpen) => !isOpen && setDialog(null)}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Set price</DialogTitle>
            <DialogDescription>
              Creates a new active price version for {dialog?.type === "price" ? dialog.model.model_name : ""}. The previous version is closed.
            </DialogDescription>
          </DialogHeader>
          <div className="grid grid-cols-2 gap-3">
            <div className="space-y-2">
              <Label htmlFor="pr-in">Input / 1M (INR)</Label>
              <Input id="pr-in" inputMode="decimal" value={form.input_price ?? ""} onChange={(event) => setForm({ ...form, input_price: event.target.value })} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="pr-out">Output / 1M (INR)</Label>
              <Input id="pr-out" inputMode="decimal" value={form.output_price ?? ""} onChange={(event) => setForm({ ...form, output_price: event.target.value })} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="pr-pin">Provider input cost / 1M</Label>
              <Input id="pr-pin" inputMode="decimal" value={form.provider_input ?? ""} onChange={(event) => setForm({ ...form, provider_input: event.target.value })} />
            </div>
            <div className="space-y-2">
              <Label htmlFor="pr-pout">Provider output cost / 1M</Label>
              <Input id="pr-pout" inputMode="decimal" value={form.provider_output ?? ""} onChange={(event) => setForm({ ...form, provider_output: event.target.value })} />
            </div>
          </div>
          <DialogFooter>
            <Button variant="outline" onClick={() => setDialog(null)}>Cancel</Button>
            <Button onClick={submitPrice} disabled={!form.input_price || !form.output_price || configurePrice.isPending}>
              {configurePrice.isPending ? "Activating…" : "Activate price"}
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
