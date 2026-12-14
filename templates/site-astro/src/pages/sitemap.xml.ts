import type { APIRoute } from 'astro';
import { absolute, articleUrl, articles, site } from '../lib/site';

// One flat urlset: no nested sitemap-index (Gosmax lesson); split before 50 000 URLs.
const LIMIT = 50000;

export const GET: APIRoute = () => {
  const urls = ['/', '/about/', '/privacy/', ...site.sections.map((section) => `/${section.slug}/`),
    ...articles.map((item) => articleUrl(item.frontmatter))];
  if (urls.length > LIMIT) throw new Error('Sitemap exceeds 50 000 URLs; split it');
  const body = urls.map((url) => `  <url><loc>${absolute(url)}</loc></url>`).join('\n');
  return new Response(`<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n${body}\n</urlset>\n`,
    { headers: { 'Content-Type': 'application/xml; charset=utf-8' } });
};
