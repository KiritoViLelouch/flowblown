import { build } from 'esbuild';
import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';

const project = new URL('../', import.meta.url);
const product = JSON.parse(await readFile(new URL('../../src/product.json', project), 'utf8'));
await writeFile(new URL('src/product.js', project),
  'export const product = Object.freeze(' + JSON.stringify(product) + ');\n');
await mkdir(new URL('dist/css/', project), { recursive: true });
for (const file of ['tokens.css', 'components.css', 'host.css']) {
  await copyFile(new URL('src/css/' + file, project), new URL('dist/css/' + file, project));
}
await copyFile(new URL('src/host.html', project), new URL('dist/index.html', project));
await build({
  absWorkingDir: fileURLToPath(project),
  entryPoints: ['src/host.js'],
  outfile: 'dist/host.js',
  bundle: true,
  format: 'esm',
});
