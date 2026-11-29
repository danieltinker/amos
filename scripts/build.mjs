// Builds the office and portal frontend into dist/ (served by the backend).
//   node scripts/build.mjs          production bundle, real API only
//   node scripts/build.mjs --mock   development bundle with sample data, into dist-mock/
// The mock transport is linked only with --mock; the production bundle never contains it.
import { build } from 'esbuild';
import { mkdir, copyFile, rm } from 'node:fs/promises';

const mock = process.argv.includes('--mock');
const outdir = mock ? 'dist-mock' : 'dist';
const transport = mock ? './frontend/src/transport/mock.ts' : './frontend/src/transport/http.ts';

await rm(outdir, { recursive: true, force: true });
await mkdir(outdir, { recursive: true });

await build({
  entryPoints: ['frontend/main.tsx'],
  bundle: true,
  minify: true,
  sourcemap: mock,
  outfile: `${outdir}/app.js`,
  target: 'es2022',
  jsx: 'automatic',
  alias: { 'tik-transport': transport },
  define: { 'process.env.NODE_ENV': mock ? '"development"' : '"production"' },
  legalComments: 'none',
  logLevel: 'warning',
});

await build({
  entryPoints: ['frontend/src/styles/index.css'],
  bundle: true,
  minify: true,
  outfile: `${outdir}/styles.css`,
  loader: { '.woff2': 'file' },
  assetNames: 'fonts/[name]-[hash]',
  logLevel: 'warning',
});

await copyFile('frontend/index.html', `${outdir}/index.html`);
console.log(`built ${outdir}/${mock ? ' (mock data, development only)' : ''}`);
