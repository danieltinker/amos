import { createContext, useContext } from 'react';
import type { AppConfig, Catalog, CatalogEntry, Me } from '../types';

export interface AppState {
  config: AppConfig;
  me: Me;
  catalog: CatalogEntry[];
  labels: Catalog;
  /** Display names of staff actors, for history sentences and "filed by". */
  names: Record<string, string>;
  isAdmin: boolean;
  signOut: () => Promise<void>;
}

export const AppContext = createContext<AppState | null>(null);

export function useApp(): AppState {
  const state = useContext(AppContext);
  if (!state) throw new Error('useApp outside AppContext');
  return state;
}

export function kindLabel(labels: Catalog, kind: string | null | undefined): string {
  if (!kind) return 'מסמך שלא זוהה';
  return labels[kind] ?? 'מסמך';
}

/** Catalog entries grouped for <optgroup> and checkbox lists, in catalog order. */
export function groupedCatalog(catalog: CatalogEntry[]): [string, CatalogEntry[]][] {
  const groups = new Map<string, CatalogEntry[]>();
  for (const entry of catalog) {
    const group = entry.group || 'מסמכים';
    groups.set(group, [...(groups.get(group) ?? []), entry]);
  }
  return [...groups.entries()];
}
