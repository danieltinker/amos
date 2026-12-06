// Development-only transport: answers from the in-browser mock server with a little latency.
import { handle, pagePicture } from '../mock/server';
import type { Transport } from './types';

function pause(ms: number): Promise<void> {
  return new Promise(resolve => window.setTimeout(resolve, ms));
}

export const transport: Transport = {
  kind: 'mock',
  async send(request) {
    if (request.onProgress) {
      for (const percent of [15, 40, 70, 100]) {
        await pause(120);
        request.onProgress(percent);
      }
    } else {
      await pause(120 + Math.random() * 120);
    }
    const reply = handle(request.method, request.path, request.json, request.form);
    return { status: reply.status, body: JSON.parse(JSON.stringify(reply.body)) };
  },
  assetUrl(path) {
    return pagePicture(path);
  },
  async blob(path) {
    await pause(150);
    if (path === '/analytics/export.csv') {
      return new Blob(['run_id,document_id,decision_code,judge_verdict,reader_outcome,category\nrun-1,doc-1,owner_unknown,hold,ok,wrong_owner\n'], { type: 'text/csv' });
    }
    return new Blob(['%PDF-1.4 synthetic sample'], { type: 'application/pdf' });
  },
};
