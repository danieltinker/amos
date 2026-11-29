// The seam between the API layer and the network. The production build links
// `http.ts`; the development mock build links `mock.ts` instead (see scripts/build.mjs).

export interface TransportRequest {
  method: 'GET' | 'POST' | 'PATCH' | 'DELETE';
  /** Path below /api, for example `/inbox?tab=todo`. */
  path: string;
  json?: unknown;
  form?: FormData;
  csrf: string;
  onProgress?: (percent: number) => void;
}

export interface TransportResponse {
  status: number;
  body: unknown;
}

export interface Transport {
  kind: 'http' | 'mock';
  send(request: TransportRequest): Promise<TransportResponse>;
  /** A URL an <img> or <iframe> can load, for document originals and previews. */
  assetUrl(path: string): string;
  /** Download a file below /api as a Blob (test fixtures). Null when it is not there. */
  blob(path: string): Promise<Blob | null>;
}
