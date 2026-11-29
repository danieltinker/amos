import type { Transport, TransportRequest, TransportResponse } from './types';

function headersFor(request: TransportRequest): Record<string, string> {
  const headers: Record<string, string> = {};
  if (request.method !== 'GET') headers['X-CSRF-Token'] = request.csrf;
  if (request.json !== undefined) headers['Content-Type'] = 'application/json';
  return headers;
}

function parseBody(text: string): unknown {
  if (!text) return null;
  try {
    return JSON.parse(text);
  } catch {
    return { detail: text };
  }
}

async function sendWithFetch(request: TransportRequest): Promise<TransportResponse> {
  const body = request.form ?? (request.json !== undefined ? JSON.stringify(request.json) : undefined);
  let response: Response;
  try {
    response = await fetch('/api' + request.path, {
      method: request.method,
      credentials: 'same-origin',
      headers: headersFor(request),
      body,
    });
  } catch {
    return { status: 0, body: null };
  }
  return { status: response.status, body: parseBody(await response.text()) };
}

/** XMLHttpRequest is used only when the caller wants upload progress. */
function sendWithProgress(request: TransportRequest): Promise<TransportResponse> {
  return new Promise(resolve => {
    const xhr = new XMLHttpRequest();
    xhr.open(request.method, '/api' + request.path);
    for (const [name, value] of Object.entries(headersFor(request))) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = event => {
      if (event.lengthComputable && request.onProgress) {
        request.onProgress(Math.round((event.loaded / event.total) * 100));
      }
    };
    xhr.onload = () => resolve({ status: xhr.status, body: parseBody(xhr.responseText) });
    xhr.onerror = () => resolve({ status: 0, body: null });
    xhr.send(request.form ?? (request.json !== undefined ? JSON.stringify(request.json) : null));
  });
}

export const transport: Transport = {
  kind: 'http',
  send(request) {
    return request.onProgress ? sendWithProgress(request) : sendWithFetch(request);
  },
  assetUrl(path) {
    return '/api' + path;
  },
  async blob(path) {
    try {
      const response = await fetch('/api' + path, { credentials: 'same-origin' });
      return response.ok ? await response.blob() : null;
    } catch {
      return null;
    }
  },
};
