import { ImageOff } from "lucide-react";
import { useState } from "react";

/* A picture in a note: the image, and a caption under it (the Markdown's alt text). Pictures are uploaded to PIP on
   this PC (<data>/note_images) when picked, pasted or dropped. */
export function ImageBlock({ id, src, caption, onCaption }: {
  id: string; src: string; caption: string; onCaption: (v: string) => void;
}) {
  const [broken, setBroken] = useState(false);
  return (
    <figure className="my-1">
      {broken ? (
        <div className="flex h-32 items-center justify-center gap-2 rounded-[12px] bg-paper-2 text-sm text-muted">
          <ImageOff size={16} aria-hidden />The picture can't be shown.</div>
      ) : (
        <img src={src} alt={caption || "Picture"} loading="lazy" onError={() => setBroken(true)} draggable={false}
          className="max-h-[520px] max-w-full rounded-[12px] bg-paper-2 object-contain" />
      )}
      <input data-edit={id} aria-label="Caption" value={caption} placeholder="Add a caption" onChange={(e) => onCaption(e.target.value)}
        className="mt-1.5 w-full bg-transparent text-sm text-muted outline-none placeholder:text-muted/70 focus:text-ink-2" />
    </figure>
  );
}
