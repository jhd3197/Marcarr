// Copy src/*.css into dist/. Used by `npm run build` so the kit builds on
// Windows too (`cp` is not available in cmd.exe).
import { copyFileSync, mkdirSync, readdirSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = join(dirname(fileURLToPath(import.meta.url)), '..');
const src = join(root, 'src');
const dest = join(root, 'dist');
mkdirSync(dest, { recursive: true });
let n = 0;
for (const name of readdirSync(src)) {
  if (!name.endsWith('.css')) continue;
  copyFileSync(join(src, name), join(dest, name));
  n += 1;
}
if (n === 0) {
  console.error('copy-css: no .css files in', src);
  process.exit(1);
}
