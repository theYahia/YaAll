import { readFileSync } from 'node:fs';
import { defineConfig } from 'astro/config';

const site = JSON.parse(readFileSync(new URL('./site.config.json', import.meta.url), 'utf-8'));

// Static output only: SSR and mass prerender of cards caused OOM on Gosmax.
export default defineConfig({
  site: site.url,
  output: 'static',
  trailingSlash: 'always',
  build: { format: 'directory' },
});
