import type { ArtifactItem } from './ManusLeftPanel';
import { resolveImageUrl } from './image-url';

export interface ReportChartPreview {
  src: string;
  title?: string;
}

type ChartArtifact = Pick<ArtifactItem, 'type' | 'content'> & { sourceAgent?: string };

export function preferPrimaryReport<T extends ChartArtifact>(artifacts: T[]): T[] {
  const primary = [...artifacts]
    .reverse()
    .find(
      artifact =>
        artifact.type === 'html' &&
        !artifact.sourceAgent &&
        typeof artifact.content === 'string' &&
        /data-neu-chart-preview=["']true["']/i.test(artifact.content),
    );
  if (!primary) return artifacts;
  return artifacts.filter(artifact => artifact.type !== 'html' || artifact.sourceAgent || artifact === primary);
}

const shapeSelector = 'rect, path, line, circle, ellipse, polyline, polygon';

function caption(text?: string | null): string | undefined {
  return text?.trim().replace(/\s+/g, ' ').slice(0, 120) || undefined;
}

function dimension(value: string | null): number {
  if (!value || !/^\d+(?:\.\d+)?(?:px)?$/i.test(value.trim())) return 0;
  return Number.parseFloat(value);
}

function chartSize(svg: SVGSVGElement): { width: number; height: number } | null {
  const viewBox = svg
    .getAttribute('viewBox')
    ?.trim()
    .split(/[\s,]+/)
    .map(Number);
  const width = viewBox?.length === 4 ? viewBox[2] : dimension(svg.getAttribute('width'));
  const height = viewBox?.length === 4 ? viewBox[3] : dimension(svg.getAttribute('height'));

  // Small icons and decorative marks should not become the conversation preview.
  if (
    !Number.isFinite(width) ||
    !Number.isFinite(height) ||
    width < 150 ||
    height < 80 ||
    svg.querySelectorAll(shapeSelector).length < 3
  ) {
    return null;
  }
  return { width, height };
}

function localImageSource(src: string): string | null {
  const value = src.trim();
  if (/^data:image\/(?:png|jpe?g|gif|webp|bmp|svg\+xml)(?:;[^,]*)?,/i.test(value)) return value;
  if ((!value.startsWith('/') && !/^https?:\/\//i.test(value)) || typeof window === 'undefined') return null;

  try {
    const resolved = resolveImageUrl(value);
    const pageOrigin = window.location.origin;
    const backendOrigin = new URL(process.env.API_BASE_URL || pageOrigin, pageOrigin).origin;
    const url = new URL(resolved, pageOrigin);
    if (!['http:', 'https:'].includes(url.protocol)) return null;
    return [pageOrigin, backendOrigin].includes(url.origin) ? resolved : null;
  } catch {
    return null;
  }
}

function svgPreview(svg: SVGSVGElement, size: { width: number; height: number }, styles: string): string {
  const copy = svg.cloneNode(true) as SVGSVGElement;
  // The report is never mounted as HTML here. The extracted chart is an image.
  copy.querySelectorAll('script, foreignObject, iframe, object, embed').forEach(node => node.remove());
  for (const element of [copy, ...Array.from(copy.querySelectorAll('*'))]) {
    for (const attr of Array.from(element.attributes)) {
      if (/^on/i.test(attr.name)) {
        element.removeAttributeNode(attr);
      } else if (
        /^(?:xlink:)?href$/i.test(attr.name) &&
        !attr.value.startsWith('#') &&
        !/^data:image\/(?:png|jpe?g|gif|webp);/i.test(attr.value)
      ) {
        element.removeAttributeNode(attr);
      }
    }
  }
  copy.setAttribute('width', String(size.width));
  copy.setAttribute('height', String(size.height));
  if (!copy.hasAttribute('viewBox')) {
    copy.setAttribute('viewBox', ['0', '0', size.width, size.height].join(' '));
  }
  if (!copy.hasAttribute('font-family')) {
    copy.setAttribute('font-family', 'Microsoft YaHei, sans-serif');
  }
  if (styles) {
    const style = copy.ownerDocument.createElementNS('http://www.w3.org/2000/svg', 'style');
    style.textContent = styles;
    copy.insertBefore(style, copy.firstChild);
  }

  const markup = new XMLSerializer().serializeToString(copy);
  return 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(markup);
}

function reportPreview(html: string, primaryOnly = false): ReportChartPreview | null {
  if (typeof document === 'undefined' || !/<(?:svg|img)\b/i.test(html)) return null;
  // Template contents remain inert and are never attached to the document.
  const template = document.createElement('template');
  template.innerHTML = html;
  const root = template.content;
  const primary = root.querySelector<HTMLImageElement>('img[data-neu-chart-preview="true"]');
  if (primary) {
    const src = localImageSource(primary.getAttribute('src') || '');
    if (src) return { src, title: caption(primary.getAttribute('alt')) };
  }
  if (primaryOnly) return null;
  const styles = Array.from(root.querySelectorAll('style'), node => node.textContent || '').join('\n');
  for (const svg of root.querySelectorAll<SVGSVGElement>('svg')) {
    const size = chartSize(svg);
    if (!size) continue;
    const svgTitle = Array.from(svg.children).find(child => child.localName === 'title')?.textContent;
    const title = caption(svgTitle || svg.getAttribute('aria-label') || svg.previousElementSibling?.textContent);
    return { src: svgPreview(svg, size, styles), title };
  }

  for (const img of root.querySelectorAll<HTMLImageElement>('img')) {
    const alt = img.getAttribute('alt') || '';
    const src = img.getAttribute('src') || '';
    const width = dimension(img.getAttribute('width'));
    const height = dimension(img.getAttribute('height'));
    if (
      /\b(?:logo|icon|favicon|avatar)\b/i.test(alt + ' ' + src) ||
      (width && width < 150) ||
      (height && height < 80)
    ) {
      continue;
    }
    const safeSrc = localImageSource(src);
    if (safeSrc) return { src: safeSrc, title: caption(alt || img.previousElementSibling?.textContent) };
  }
  return null;
}

/** Use one chart from the report; fall back to an existing generated image. */
export function getReportChartPreview(artifacts: readonly ChartArtifact[]): ReportChartPreview | null {
  for (const artifact of artifacts) {
    if (artifact.type !== 'html' || typeof artifact.content !== 'string') continue;
    try {
      const preview = reportPreview(artifact.content, true);
      if (preview) return preview;
    } catch {
      // Keep the existing report/image fallback for malformed historical reports.
    }
  }
  for (const artifact of artifacts) {
    if (artifact.type !== 'html' || typeof artifact.content !== 'string') continue;
    try {
      const preview = reportPreview(artifact.content);
      if (preview) return preview;
    } catch {
      // An incomplete or invalid report must not block the rest of the message.
    }
  }
  for (const artifact of artifacts) {
    if (artifact.type !== 'image' || typeof artifact.content !== 'string') continue;
    const src = localImageSource(artifact.content);
    if (src) return { src };
  }
  return null;
}
