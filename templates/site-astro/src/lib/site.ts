import config from '../../site.config.json';

export interface Section {
  readonly slug: string;
  readonly title: string;
  readonly description: string;
}

export interface Service {
  readonly name: string;
  readonly domain: string;
  readonly purpose: string;
  readonly data_location: string;
}

export interface SiteConfig {
  readonly url: string;
  readonly brand: string;
  readonly description: string;
  readonly lang: string;
  readonly author: { readonly name: string; readonly about: string };
  readonly independence: string;
  readonly disclaimer: string | null;
  readonly how_we_check: string;
  readonly sections: readonly Section[];
  readonly metrika: { readonly counter_id: string | null };
  readonly rsya: { readonly enabled: boolean; readonly block_id: string | null };
  readonly operator: { readonly name: string | null; readonly email: string | null };
  readonly services: readonly Service[];
  readonly risk_zones: readonly string[];
}

export const site: SiteConfig = config;

export interface Source { readonly title: string; readonly url: string }
export interface Row { readonly k: string; readonly v: string }
export interface Faq { readonly q: string; readonly a: string }
export interface Affiliate {
  readonly id: string;
  readonly href: string;
  readonly label: string;
  readonly advertiser: string;
  readonly erid: string | null;
}

export interface ArticleData {
  readonly title: string;
  readonly description: string;
  readonly section: string;
  readonly slug: string;
  readonly template: 'breed' | 'howto' | 'versus' | 'checklist';
  readonly status: string;
  readonly updated: string;
  readonly summary: readonly Row[];
  readonly checked: string;
  readonly sources: readonly Source[];
  readonly faq: readonly Faq[];
  readonly related: readonly string[];
  readonly affiliate: readonly Affiliate[];
  readonly cta_m3: boolean;
  readonly urgent: string | null;
}

interface ArticleModule {
  readonly frontmatter: ArticleData;
  readonly Content: unknown;
}

const modules = import.meta.glob<ArticleModule>('../content/articles/**/*.md', { eager: true });

// Only owner-approved articles are built; drafts never reach dist or the sitemap.
export const articles = Object.values(modules)
  .filter((item) => item.frontmatter.status === 'approved')
  .sort((a, b) => a.frontmatter.title.localeCompare(b.frontmatter.title, 'ru'));

export function articleUrl(data: Pick<ArticleData, 'section' | 'slug'>): string {
  return `/${data.section}/${data.slug}/`;
}

export function absolute(path: string): string {
  return new URL(path, site.url).toString();
}

// Article fields come from an external writer; `<` must not close the surrounding <script>.
export function jsonForScript(value: unknown): string {
  return JSON.stringify(value)
    .replace(/</g, '\\u003c')
    .replace(/>/g, '\\u003e')
    .replace(/&/g, '\\u0026')
    .replace(/\u2028/g, '\\u2028')
    .replace(/\u2029/g, '\\u2029');
}
