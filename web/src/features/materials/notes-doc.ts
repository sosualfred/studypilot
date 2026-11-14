import { Node, mergeAttributes, type JSONContent } from "@tiptap/react";
import type { Node as PMNode } from "@tiptap/pm/model";
import { Mathematics } from "@tiptap/extension-mathematics";
import { TableKit } from "@tiptap/extension-table";
import { Markdown, type MarkdownManager } from "@tiptap/markdown";
import StarterKit from "@tiptap/starter-kit";
import type {
  CheckedParagraph,
  Citation,
  TopicOut,
} from "@studypilot/api-client";
import { putTopicNotes } from "@studypilot/api-client";
import type { Problem } from "@/lib/api";
import { where } from "./where";

/**
 * A topic's notes doc (M-25, one per topic since M-26): Tiptap's schema, citation chips, and how
 * drafts and topic notes become doc content. The doc is stored as Tiptap's JSON; the server reads
 * only the chips (`citation` nodes of kind `chunk`) to send their passages.
 */

export type ChipKind = "chunk" | "web";

/** A source inside the doc: a passage of the course (opens the viewer) or a web page. */
export const CitationChip = Node.create({
  name: "citation",
  group: "inline",
  inline: true,
  atom: true,
  selectable: true,
  addAttributes() {
    const data = (name: string) => ({
      default: "",
      parseHTML: (el: HTMLElement) => el.getAttribute(`data-${name}`) ?? "",
      renderHTML: (attrs: Record<string, string>) => ({
        [`data-${name}`]: attrs[name],
      }),
    });
    return {
      kind: data("kind"),
      ref: data("ref"),
      label: data("label"),
      title: data("title"),
    };
  },
  parseHTML: () => [{ tag: "button[data-kind][data-ref]" }],
  renderHTML: ({ node, HTMLAttributes }) => {
    const { label, title } = node.attrs as Record<string, string>;
    return [
      "button",
      mergeAttributes(HTMLAttributes, {
        type: "button",
        class: "citation-chip",
        title,
        "aria-label": `Source: ${title || label}`,
      }),
      label,
    ];
  },
});

/** A formula to edit: the one clicked (at `pos`), or a new one at the cursor (`pos` null). */
export type MathEdit = { latex: string; pos: number | null; block: boolean };

/** The doc's schema. A click on a formula asks `onMath` to edit it. */
export function notesExtensions(onMath: (edit: MathEdit) => void) {
  const onClick = (node: PMNode, pos: number) =>
    onMath({
      latex: String(node.attrs.latex ?? ""),
      pos,
      block: node.type.name === "blockMath",
    });
  return [
    StarterKit.configure({
      heading: { levels: [2, 3] },
      link: { openOnClick: false, autolink: true, defaultProtocol: "https" },
    }),
    CitationChip,
    Mathematics.configure({
      katexOptions: { throwOnError: false },
      inlineOptions: { onClick },
      blockOptions: { onClick },
    }),
    TableKit.configure({ table: { resizable: false } }),
    Markdown,
  ];
}

const host = (url: string) => {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
};

/** Only http and https open; a chip pasted from elsewhere could hold anything. */
export const isWebUrl = (url: string) => /^https?:\/\//i.test(url);

export function chip(
  kind: ChipKind,
  ref: string,
  label: string,
  title: string,
) {
  return { type: "citation", attrs: { kind, ref, label, title } };
}

function chips(p: CheckedParagraph, citations: Map<string, Citation>) {
  const course = p.chunk_ids.flatMap((id) => {
    const c = citations.get(id);
    return c ? [chip("chunk", id, where(c), where(c))] : [];
  });
  const web = (p.links ?? []).map((l) =>
    chip("web", l.url, host(l.url), l.title),
  );
  return [...course, ...web];
}

/**
 * Paragraphs (a draft's, or a topic note's) as doc content: each paragraph's Markdown, then its
 * sources as chips, at the end of its last paragraph or in a paragraph of their own after a list
 * or code.
 */
export function draftNodes(
  markdown: MarkdownManager,
  paragraphs: CheckedParagraph[],
  citations: Map<string, Citation>,
): JSONContent[] {
  return paragraphs.flatMap((p) => {
    const nodes = markdown.parse(p.text_md).content ?? [];
    const sources = chips(p, citations);
    const last = nodes.at(-1);
    if (sources.length && last?.type === "paragraph")
      last.content = [
        ...(last.content ?? []),
        { type: "text", text: " " },
        ...sources,
      ];
    else if (sources.length)
      nodes.push({ type: "paragraph", content: sources });
    return nodes;
  });
}

export const topicTitle = (t: Pick<TopicOut, "name" | "week">) =>
  t.week ? `Week ${t.week}: ${t.name}` : t.name;

/** A new note: the topic's newest topic note, or an empty paragraph. */
export function seedDoc(
  markdown: MarkdownManager,
  seed: CheckedParagraph[],
  citations: Map<string, Citation>,
): JSONContent {
  const content = draftNodes(markdown, seed, citations);
  return {
    type: "doc",
    content: content.length ? content : [{ type: "paragraph" }],
  };
}

/**
 * Where a draft goes for a cursor at `pos`: after the top-level block the cursor is in, so it
 * never lands inside a heading, a list or a sentence; or in place of an empty paragraph.
 */
export function afterBlock(doc: PMNode, pos: number): number | Range {
  const $pos = doc.resolve(pos);
  if ($pos.depth === 0) return pos;
  const block = $pos.node(1);
  const empty = block.type.name === "paragraph" && block.content.size === 0;
  return empty ? { from: $pos.before(1), to: $pos.after(1) } : $pos.after(1);
}

type Range = { from: number; to: number };

/** Text for the model, within the API's 20,000 characters. */
export const plainText = (doc: PMNode, from: number, to: number) =>
  doc.textBetween(from, to, "\n\n", " ").trim().slice(0, 20_000);

/** Wait after the last change before saving, and after a failed save before trying again. */
const SAVE_AFTER_MS = 1500;
const RETRY_AFTER_MS = 5000;

export type SaveState = "saved" | "unsaved" | "saving" | "failed" | "stale";

/**
 * Saves the doc a moment after the last change, one save at a time, with the version the edits
 * started from. A stale version stops saving: the server refuses it rather than lose the other
 * edits (409 `version_conflict`). Plain closures, not refs: the editor's callbacks call it.
 */
export function autosaver(
  topicId: string,
  version: number,
  report: (state: SaveState) => void,
) {
  let latest: PMNode | null = null;
  let dirty = false;
  let busy = false;
  let stale = false;
  let timer: number | undefined;
  const later = (ms: number) => {
    window.clearTimeout(timer);
    timer = window.setTimeout(() => void flush(), ms);
  };
  async function flush() {
    window.clearTimeout(timer);
    if (busy || !dirty || stale || !latest) return;
    busy = true;
    dirty = false;
    report("saving");
    let wait = SAVE_AFTER_MS;
    try {
      const { data } = await putTopicNotes({
        path: { topic_id: topicId },
        body: { doc: latest.toJSON() as Record<string, unknown>, version },
        throwOnError: true,
      });
      version = data.version;
      report(dirty ? "unsaved" : "saved");
    } catch (error) {
      dirty = true;
      if ((error as Problem | null)?.code === "version_conflict") {
        stale = true;
        report("stale");
      } else {
        report("failed");
        wait = RETRY_AFTER_MS;
      }
    } finally {
      busy = false;
      if (dirty && !stale) later(wait);
    }
  }
  return {
    flush,
    pending: () => dirty || busy,
    track: (doc: PMNode) => {
      latest = doc;
    },
    changed: (doc: PMNode) => {
      latest = doc;
      dirty = true;
      if (stale) return;
      report("unsaved");
      later(SAVE_AFTER_MS);
    },
  };
}
