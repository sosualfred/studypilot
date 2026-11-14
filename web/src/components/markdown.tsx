import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

/**
 * Model output and transcripts as Markdown with KaTeX math (CLAUDE.md conventions). Raw HTML in
 * the text stays text: no rehype-raw, never dangerouslySetInnerHTML.
 */
// ponytail: code blocks are plain and scroll sideways. Notes have code now (M-08); add Shiki
// highlighting when reading code in them gets hard.
export function Markdown({ children }: { children: string }) {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)] gap-2 text-sm wrap-break-word [&_ol]:list-decimal [&_ol]:pl-5 [&_pre]:overflow-x-auto [&_pre]:rounded-md [&_pre]:bg-muted [&_pre]:p-2 [&_ul]:list-disc [&_ul]:pl-5">
      <ReactMarkdown remarkPlugins={[remarkMath]} rehypePlugins={[rehypeKatex]}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
