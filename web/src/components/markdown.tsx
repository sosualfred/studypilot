import ReactMarkdown from "react-markdown";
import rehypeKatex from "rehype-katex";
import remarkMath from "remark-math";
import "katex/dist/katex.min.css";

/**
 * Model output and transcripts as Markdown with KaTeX math (CLAUDE.md conventions). Raw HTML in
 * the text stays text: no rehype-raw, never dangerouslySetInnerHTML.
 */
// ponytail: no Shiki code highlighting yet; add it when notes with code arrive (M-08).
export function Markdown({ children }: { children: string }) {
  return (
    <div className="grid gap-2 text-sm [&_ol]:list-decimal [&_ol]:pl-5 [&_ul]:list-disc [&_ul]:pl-5">
      <ReactMarkdown remarkPlugins={[remarkMath]} rehypePlugins={[rehypeKatex]}>
        {children}
      </ReactMarkdown>
    </div>
  );
}
