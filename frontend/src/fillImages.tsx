import { Fragment } from "react";

const FILL_IMAGE_RE = /\[\[ZB_IMG:([A-Za-z0-9][A-Za-z0-9_.-]{0,120})\]\]/g;

export type FillImagePart =
  | { type: "text"; text: string }
  | { type: "image"; file: string };

export function splitFillImages(text: string): FillImagePart[] {
  const source = text || "";
  const parts: FillImagePart[] = [];
  let pos = 0;
  FILL_IMAGE_RE.lastIndex = 0;
  let m: RegExpExecArray | null;
  while ((m = FILL_IMAGE_RE.exec(source)) !== null) {
    if (m.index > pos) parts.push({ type: "text", text: source.slice(pos, m.index) });
    parts.push({ type: "image", file: m[1] });
    pos = m.index + m[0].length;
  }
  if (pos < source.length) parts.push({ type: "text", text: source.slice(pos) });
  return parts.length > 0 ? parts : [{ type: "text", text: source }];
}

export function fillImageFiles(text: string): string[] {
  return splitFillImages(text)
    .filter((p): p is { type: "image"; file: string } => p.type === "image")
    .map((p) => p.file);
}

export function hasFillImage(text: string): boolean {
  return fillImageFiles(text).length > 0;
}

export function stripFillImages(text: string, replacement = "[签章图片]"): string {
  return (text || "").replace(/\[\[ZB_IMG:[A-Za-z0-9][A-Za-z0-9_.-]{0,120}\]\]/g, replacement);
}

export function fillImageUrl(tenderId: string, file: string): string {
  return `/api/tenders/${tenderId}/fill-images/${encodeURIComponent(file)}`;
}

/** 正文、表格单元格里的签章图片标记按真实缩略图渲染。 */
export function RichFillText({ text, tenderId }: { text: string; tenderId: string }) {
  const parts = splitFillImages(text);
  if (!parts.some((p) => p.type === "image")) return <>{text}</>;
  return (
    <>
      {parts.map((part, i) =>
        part.type === "image" ? (
          <img
            key={`${part.file}-${i}`}
            className="fill-inline-image"
            src={fillImageUrl(tenderId, part.file)}
            alt="签章图片"
            loading="lazy"
          />
        ) : (
          <Fragment key={`text-${i}`}>{part.text}</Fragment>
        ),
      )}
    </>
  );
}