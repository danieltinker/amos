import { build } from 'esbuild';
import { mkdir, copyFile } from 'node:fs/promises';
await mkdir('dist',{recursive:true});
await build({entryPoints:['frontend/main.tsx'],bundle:true,minify:true,outfile:'dist/app.js',target:'es2022',jsx:'automatic'});
await copyFile('frontend/index.html','dist/index.html');
await copyFile('frontend/styles.css','dist/styles.css');
