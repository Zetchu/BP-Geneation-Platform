import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkEmoji from 'remark-emoji';
import rehypeRaw from 'rehype-raw';
import rehypeSlug from 'rehype-slug';
import rehypeHighlight from 'rehype-highlight';
import type { Components } from 'react-markdown';

const components: Components = {
  // Tables: responsive with clean styling
  table: ({ children }) => (
    <div className="overflow-x-auto my-4 rounded-lg border border-border">
      <table className="min-w-full divide-y divide-border">
        {children}
      </table>
    </div>
  ),
  thead: ({ children }) => (
    <thead className="bg-bg-subtle">{children}</thead>
  ),
  th: ({ children }) => (
    <th className="px-4 py-3 text-left text-xs font-semibold text-ink-subtle uppercase tracking-wider">
      {children}
    </th>
  ),
  td: ({ children }) => (
    <td className="px-4 py-3 text-sm text-ink-muted border-t border-border">
      {children}
    </td>
  ),
  tr: ({ children }) => (
    <tr className="hover:bg-bg-subtle transition-colors">{children}</tr>
  ),

  // Blockquotes as Notion-like callout boxes
  blockquote: ({ children }) => {
    // Detect callout type from first text content
    const text = extractText(children);
    const { type, icon } = detectCalloutType(text);

    const styles: Record<string, string> = {
      info: 'bg-info-soft border-info text-ink',
      warning: 'bg-warn-soft border-warn text-ink',
      success: 'bg-success-soft border-success text-ink',
      error: 'bg-danger-soft border-danger text-ink',
      default: 'bg-bg-muted border-border-strong text-ink',
    };

    return (
      <div className={`my-4 p-4 border-l-4 rounded-r-lg ${styles[type]}`}>
        {icon && <span className="mr-2">{icon}</span>}
        <div className="[&>p]:m-0 [&>p]:text-ink">{children}</div>
      </div>
    );
  },

  // Task list checkboxes
  input: ({ checked, ...props }) => (
    <input
      type="checkbox"
      checked={checked}
      readOnly
      className="mr-2 rounded border-border-strong text-accent cursor-default"
      {...props}
    />
  ),

  // Code blocks with syntax highlighting
  code: ({ className, children, ...props }) => {
    const isInline = !className;
    if (isInline) {
      return (
        <code
          className="px-1.5 py-0.5 bg-bg-muted text-ink rounded text-[0.85em] font-mono"
          {...props}
        >
          {children}
        </code>
      );
    }
    // Block code — rehype-highlight adds language classes. Code blocks stay
    // deliberately dark (the highlight.js theme targets a dark ground).
    return (
      <code
        className={`${className || ''} block overflow-x-auto p-4 text-[#e7e5e4] text-sm leading-relaxed`}
        {...props}
      >
        {children}
      </code>
    );
  },

  // Warm ink (#1a1714), not neutral black — a cool black block on a warm
  // stone card reads as a foreign object. The <pre> owns the background so
  // there's exactly one; the border gives it an edge against the card.
  pre: ({ children }) => (
    <pre className="my-4 rounded-lg overflow-hidden bg-[#1a1714] border border-[#2a2521]">
      {children}
    </pre>
  ),

  // Headers with subtle anchor links
  h1: ({ children, id }) => (
    <h1 id={id} className="text-2xl font-bold mt-8 mb-4 text-ink first:mt-0 group">
      {children}
      {id && <AnchorLink id={id} />}
    </h1>
  ),
  h2: ({ children, id }) => (
    <h2 id={id} className="text-xl font-bold mt-8 mb-3 text-ink group">
      {children}
      {id && <AnchorLink id={id} />}
    </h2>
  ),
  h3: ({ children, id }) => (
    <h3 id={id} className="text-lg font-semibold mt-6 mb-2 text-ink group">
      {children}
      {id && <AnchorLink id={id} />}
    </h3>
  ),
  h4: ({ children, id }) => (
    <h4 id={id} className="text-base font-semibold mt-4 mb-2 text-ink group">
      {children}
      {id && <AnchorLink id={id} />}
    </h4>
  ),

  // Paragraphs
  p: ({ children }) => (
    <p className="my-2 leading-relaxed text-ink-muted">{children}</p>
  ),

  // Lists
  ul: ({ children }) => (
    <ul className="my-2 ml-4 space-y-1 list-disc marker:text-ink-faint">{children}</ul>
  ),
  ol: ({ children }) => (
    <ol className="my-2 ml-4 space-y-1 list-decimal marker:text-ink-subtle">{children}</ol>
  ),
  li: ({ children }) => (
    <li className="text-ink-muted leading-relaxed">{children}</li>
  ),

  // Links
  a: ({ href, children }) => (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      className="text-accent hover:text-accent-hover underline decoration-1 underline-offset-2 transition-colors"
    >
      {children}
    </a>
  ),

  // Horizontal rule
  hr: () => <hr className="my-6 border-border" />,

  // Strong/emphasis
  strong: ({ children }) => (
    <strong className="font-semibold text-ink">{children}</strong>
  ),

  // Images
  img: ({ src, alt }) => (
    <img
      src={src}
      alt={alt || ''}
      className="my-4 rounded-lg max-w-full h-auto shadow-sm"
    />
  ),
};

// Anchor link component for headers
function AnchorLink({ id }: { id: string }) {
  return (
    <a
      href={`#${id}`}
      className="ml-2 opacity-0 group-hover:opacity-40 text-ink-faint hover:text-ink-muted transition-opacity no-underline"
      aria-label="Link to this section"
    >
      #
    </a>
  );
}

// Extract text from React children for callout detection
function extractText(children: React.ReactNode): string {
  if (typeof children === 'string') return children;
  if (Array.isArray(children)) {
    return children.map(extractText).join('');
  }
  if (children && typeof children === 'object' && 'props' in children) {
    return extractText((children as any).props?.children);
  }
  return '';
}

// Detect callout type from content
function detectCalloutType(text: string): { type: string; icon: string } {
  const lower = text.toLowerCase().trim();
  if (lower.startsWith('warning') || lower.startsWith('caution') || lower.includes('⚠'))
    return { type: 'warning', icon: '⚠️' };
  if (lower.startsWith('note') || lower.startsWith('info') || lower.includes('ℹ'))
    return { type: 'info', icon: 'ℹ️' };
  if (lower.startsWith('tip') || lower.startsWith('success') || lower.includes('✅'))
    return { type: 'success', icon: '✅' };
  if (lower.startsWith('error') || lower.startsWith('danger') || lower.includes('❌'))
    return { type: 'error', icon: '❌' };
  return { type: 'default', icon: '' };
}

interface MarkdownRendererProps {
  content: string;
  className?: string;
}

export function MarkdownRenderer({ content, className = '' }: MarkdownRendererProps) {
  if (!content) return null;

  return (
    <div className={`markdown-renderer ${className}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm, [remarkEmoji, { accessible: true }]]}
        rehypePlugins={[rehypeRaw, rehypeSlug, rehypeHighlight]}
        components={components}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
