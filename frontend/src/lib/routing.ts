/** Pure helpers for the admin routing screen (unit-tested). */

export interface OrderableProvider {
  provider_id: string;
  preview_eligible: boolean;
}

export function moveItem<T>(items: T[], index: number, direction: -1 | 1): T[] {
  const target = index + direction;
  if (index < 0 || index >= items.length || target < 0 || target >= items.length) {
    return items;
  }
  const next = [...items];
  [next[index], next[target]] = [next[target], next[index]];
  return next;
}

/**
 * Which provider the engine would pick first: the first provider in the
 * configured order that is eligible (active provider + active model).
 */
export function previewProviderId(
  providers: OrderableProvider[],
  order: string[],
): string | null {
  for (const providerId of order) {
    const provider = providers.find((entry) => entry.provider_id === providerId);
    if (provider?.preview_eligible) return providerId;
  }
  return null;
}
