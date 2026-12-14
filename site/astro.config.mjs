import { defineConfig } from 'astro/config';
import starlight from '@astrojs/starlight';

// The handbook is always mounted at `/handbook/`; only the site root changes between the
// public deployment and an instance. A GitHub project page adds the repository name.
const base = (process.env.SITE_BASE ?? '/handbook/').replace(/\/*$/, '/');
const site = process.env.SITE_URL ?? 'http://localhost:4321';

export default defineConfig({
  site,
  base,
  trailingSlash: 'always',
  integrations: [
    starlight({
      title: 'Fact Spreader',
      description: 'Handbook for the Fact Spreader fact-checking service.',
      favicon: '/favicon.svg',
      // The mark and the wordmark are the same pair the application header uses. The
      // wordmark next to the mark already names the product, so the image is decorative.
      logo: {
        src: './src/assets/fact-spreader-logo.svg',
        alt: '',
      },
      customCss: ['./src/styles/custom.css'],
      // Light is the only theme, as in the application. The provider sets it before paint
      // and the select is removed instead of hidden behind CSS.
      components: {
        ThemeProvider: './src/components/ThemeProvider.astro',
        ThemeSelect: './src/components/ThemeSelect.astro',
      },
      head: [
        { tag: 'meta', attrs: { name: 'theme-color', content: '#f2f8f9' } },
        { tag: 'meta', attrs: { name: 'color-scheme', content: 'light' } },
      ],
      expressiveCode: {
        themes: ['starlight-light'],
        styleOverrides: { borderRadius: '5px' },
      },
      lastUpdated: false,
      credits: false,
      // The project supplies `src/pages/404.astro`; do not inject a second route at `/404`.
      disable404Route: true,
      editLink: {
        baseUrl: 'https://github.com/caboe/fact-spreader-server/edit/main/handbook/content/',
      },
      social: [
        {
          icon: 'github',
          label: 'GitHub',
          href: 'https://github.com/caboe/fact-spreader-server',
        },
      ],
      sidebar: [
        {
          label: 'Using Fact Spreader',
          items: [
            { label: 'Overview', link: '/' },
            { label: 'Signing in', slug: 'signing-in' },
            { label: 'Checking a claim', slug: 'checking-a-claim' },
            { label: 'Reading a report', slug: 'reading-a-report' },
            { label: 'Verdicts', slug: 'verdicts' },
            { label: 'Raw retrieval and graph', slug: 'raw-retrieval' },
            { label: 'API keys', slug: 'api-keys' },
          ],
        },
        {
          label: 'Operating Fact Spreader',
          items: [
            { label: 'Install on a Linux server', slug: 'operating/install-linux' },
            { label: 'User permissions', slug: 'operating/users' },
            { label: 'The editorial queue', slug: 'operating/editorial' },
            { label: 'Federation', slug: 'operating/federation' },
          ],
        },
      ],
    }),
  ],
});
