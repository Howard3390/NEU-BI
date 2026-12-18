/** Resolve image paths like `/images/xxx.png` to full backend URLs in dev mode */
export const resolveImageUrl = (src: string): string => {
  if (!src) return src;
  if (/^https?:\/\//.test(src)) return src;
  if (src.startsWith('/images/')) {
    const base = process.env.API_BASE_URL || '';
    return base ? `${base}${src}` : src;
  }
  return src;
};
