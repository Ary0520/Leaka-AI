import { MetadataRoute } from 'next'
import { TOOLS } from './alternatives/tools'

export default function sitemap(): MetadataRoute.Sitemap {
  return [
    {
      url: 'https://www.leaka.live',
      lastModified: new Date(),
      changeFrequency: 'weekly',
      priority: 1,
    },
    {
      url: 'https://www.leaka.live/blog/five-open-source-apps',
      lastModified: new Date('2026-12-13'),
      changeFrequency: 'monthly',
      priority: 0.9,
    },
    ...['', ...TOOLS.map((t) => `/${t.slug}`)].map((path) => ({
      url: `https://www.leaka.live/alternatives${path}`,
      lastModified: new Date(),
      changeFrequency: 'monthly' as const,
      priority: 0.9,
    })),
    {
      url: 'https://www.leaka.live/login',
      lastModified: new Date(),
      changeFrequency: 'monthly',
      priority: 0.8,
    },
  ]
}
