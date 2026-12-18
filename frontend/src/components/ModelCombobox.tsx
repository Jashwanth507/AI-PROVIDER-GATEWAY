import { Check, ChevronsUpDown, Search } from "lucide-react";
import { useMemo, useState } from "react";

import type { ModelOut } from "@/hooks/use-models";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

export interface ModelPriceSummary {
  inputPerMillion: string;
  outputPerMillion: string;
  currency: string;
}

function familyOf(modelName: string): string {
  const lowered = modelName.toLowerCase();
  const families: Array<[string, string]> = [
    ["claude", "Claude"],
    ["deepseek", "DeepSeek"],
    ["gemini", "Gemini"],
    ["glm", "GLM"],
    ["mimo", "Mimo"],
    ["qwen", "Qwen"],
    ["gpt", "OpenAI"],
    ["opus", "Claude"],
    ["sonnet", "Claude"],
    ["fable", "Claude"],
  ];
  for (const [needle, family] of families) {
    if (lowered.includes(needle)) return family;
  }
  return "Other";
}

function perThousand(perMillion: string | undefined): string | null {
  if (!perMillion) return null;
  const value = Number(perMillion) / 1000;
  if (!Number.isFinite(value)) return null;
  return value === 0 ? "0" : value.toFixed(4).replace(/0+$/, "").replace(/\.$/, "");
}

/**
 * Themed, searchable model picker (replaces the native select, which was
 * unreadable in dark mode). Groups by model family and shows per-1K prices.
 */
export function ModelCombobox({
  models,
  prices,
  value,
  onChange,
  disabled = false,
}: {
  models: ModelOut[];
  prices: Record<string, ModelPriceSummary>;
  value: string;
  onChange: (modelName: string) => void;
  disabled?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");

  // Pricing is known once at least one price row has loaded. Until then no
  // model is marked unavailable, so a slow pricing call never blocks the picker.
  const pricingKnown = Object.keys(prices).length > 0;
  const options = useMemo(
    () =>
      models
        .map((model) => {
          const price = prices[model.id];
          const inputPer1k = perThousand(price?.inputPerMillion);
          const outputPer1k = perThousand(price?.outputPerMillion);
          return {
            id: model.id,
            name: model.model_name,
            displayName: model.display_name,
            family: familyOf(model.model_name),
            inputPer1k,
            outputPer1k,
            free: Boolean(price && Number(price.inputPerMillion) === 0 && Number(price.outputPerMillion) === 0),
            mock: model.provider_is_mock,
            // The gateway rejects calls to a model without a price
            // ("Pricing is not configured for this model").
            unavailable: pricingKnown && !price,
          };
        })
        // Usable models first; order is otherwise preserved.
        .sort((a, b) => Number(a.unavailable) - Number(b.unavailable)),
    [models, prices, pricingKnown],
  );

  const selected =
    options.find((option) => option.name === value) ??
    options.find((option) => !option.unavailable) ??
    options[0];
  const filtered = useMemo(() => {
    const needle = search.trim().toLowerCase();
    if (!needle) return options;
    return options.filter((option) =>
      [option.name, option.displayName, option.family].some((field) =>
        field.toLowerCase().includes(needle),
      ),
    );
  }, [options, search]);
  const groups = useMemo(() => {
    const byFamily = new Map<string, typeof filtered>();
    for (const option of filtered) {
      byFamily.set(option.family, [...(byFamily.get(option.family) ?? []), option]);
    }
    return [...byFamily.entries()].sort(([a], [b]) => a.localeCompare(b));
  }, [filtered]);

  const choose = (name: string) => {
    onChange(name);
    setOpen(false);
    setSearch("");
  };

  return (
    <div className="relative">
      <button
        type="button"
        disabled={disabled}
        onClick={() => setOpen((current) => !current)}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label="Model"
        className="flex h-9 w-full items-center justify-between gap-2 rounded-md border border-input bg-background px-3 text-sm text-foreground shadow-sm focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring disabled:cursor-not-allowed disabled:opacity-50"
      >
        <span className="min-w-0 truncate">
          {selected ? selected.displayName : "Select a model…"}
          {selected && selected.inputPer1k && (
            <span className="ml-2 text-xs text-muted-foreground">
              ₹{selected.inputPer1k}/1K in · ₹{selected.outputPer1k}/1K out
            </span>
          )}
          {selected?.free && <Badge variant="success" className="ml-2">free</Badge>}
        </span>
        <ChevronsUpDown className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
      </button>

      {open && (
        <>
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} aria-hidden />
          <div className="absolute z-50 mt-1 w-full overflow-hidden rounded-md border bg-popover text-popover-foreground shadow-lg">
            <div className="flex items-center gap-2 border-b px-2.5 py-2">
              <Search className="h-4 w-4 text-muted-foreground" aria-hidden />
              <Input
                autoFocus
                value={search}
                onChange={(event) => setSearch(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === "Escape") setOpen(false);
                }}
                placeholder="Search models…"
                aria-label="Search models"
                className="h-7 border-0 bg-transparent px-0 shadow-none focus-visible:ring-0"
              />
            </div>
            <div role="listbox" aria-label="Models" className="max-h-72 overflow-y-auto p-1">
              {groups.length === 0 ? (
                <p className="p-3 text-sm text-muted-foreground">No models match.</p>
              ) : (
                groups.map(([family, entries]) => (
                  <div key={family}>
                    <p className="px-2 pb-1 pt-2 text-[11px] font-medium uppercase tracking-wide text-muted-foreground">
                      {family}
                    </p>
                    {entries.map((option) => (
                      <button
                        key={option.id}
                        type="button"
                        role="option"
                        aria-selected={option.name === selected?.name}
                        aria-disabled={option.unavailable || undefined}
                        disabled={option.unavailable}
                        title={option.unavailable ? "Not available yet: an administrator has not set a price for this model." : undefined}
                        onClick={() => choose(option.name)}
                        className={cn(
                          "flex w-full items-center justify-between gap-2 rounded-sm px-2 py-1.5 text-left text-sm hover:bg-accent hover:text-accent-foreground disabled:cursor-not-allowed disabled:opacity-50 disabled:hover:bg-transparent",
                          option.name === selected?.name && "bg-accent/60",
                        )}
                      >
                        <span className="flex min-w-0 items-center gap-2">
                          {option.name === selected?.name ? (
                            <Check className="h-3.5 w-3.5 shrink-0" aria-hidden />
                          ) : (
                            <span className="w-3.5 shrink-0" />
                          )}
                          <span className="truncate">{option.displayName}</span>
                          {option.mock && <Badge variant="warning">mock</Badge>}
                          {option.free && <Badge variant="success">free</Badge>}
                        </span>
                        <span className="shrink-0 text-xs text-muted-foreground tabular-nums">
                          {option.inputPer1k
                            ? `₹${option.inputPer1k} / ₹${option.outputPer1k} per 1K`
                            : option.free
                              ? ""
                              : option.unavailable
                                ? "not available yet"
                                : "no price"}
                        </span>
                      </button>
                    ))}
                  </div>
                ))
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
}
