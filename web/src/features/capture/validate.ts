export const MB = 1024 * 1024;
export const MAX_IMAGE_BYTES = 15 * MB;
export const MAX_PDF_BYTES = 25 * MB;
export const MAX_TEXT_CHARS = 50_000;

const IMAGE_TYPES = ["image/jpeg", "image/png", "image/webp", "image/heic"];
const IMAGE_EXT = /\.(jpe?g|png|webp|heic)$/i;
const PDF_EXT = /\.pdf$/i;

export function fileKind(file: File): "image" | "pdf" | null {
  if (file.type === "application/pdf" || PDF_EXT.test(file.name)) return "pdf";
  if (IMAGE_TYPES.includes(file.type) || IMAGE_EXT.test(file.name)) {
    return "image";
  }
  return null;
}

/** Returns an error message, or null when the file can be uploaded. */
export function validateFile(file: File): string | null {
  const kind = fileKind(file);
  if (!kind) return "Use a JPEG, PNG, WebP or HEIC image, or a PDF.";
  if (kind === "image" && file.size > MAX_IMAGE_BYTES) {
    return "Images can be up to 15 MB.";
  }
  if (kind === "pdf" && file.size > MAX_PDF_BYTES) {
    return "PDFs can be up to 25 MB.";
  }
  return null;
}

export function validateText(text: string): string | null {
  if (!text.trim()) return "Paste some text or add a file.";
  if (text.length > MAX_TEXT_CHARS) {
    return "Text can be up to 50,000 characters.";
  }
  return null;
}
