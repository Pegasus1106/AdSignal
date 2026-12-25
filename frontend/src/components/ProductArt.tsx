/** Locally drawn product illustrations (no external image hosts, so tag tests see no extra requests). */

import type { ReactElement } from "react";

type Icon = (c: string) => ReactElement;

const icons: Record<string, Icon> = {
  tent: (c) => <><path d="M20 78 L50 24 L80 78 Z" fill={c} opacity=".85" /><path d="M50 24 L50 78 M42 78 L50 58 L58 78" stroke="#fff" strokeWidth="3" fill="none" /></>,
  bag: (c) => <><rect x="30" y="20" width="40" height="62" rx="18" fill={c} opacity=".85" /><path d="M36 38 H64 M36 52 H64 M36 66 H64" stroke="#fff" strokeWidth="3" /></>,
  pack: (c) => <><rect x="28" y="28" width="44" height="54" rx="10" fill={c} opacity=".85" /><path d="M40 28 V20 H60 V28" stroke={c} strokeWidth="5" fill="none" /><rect x="38" y="52" width="24" height="16" rx="4" fill="#fff" opacity=".8" /></>,
  flame: (c) => <><rect x="30" y="66" width="40" height="14" rx="4" fill={c} opacity=".6" /><path d="M50 20 C62 36 66 46 60 58 C56 66 44 66 40 58 C35 48 44 42 46 32 C48 40 52 42 50 20 Z" fill={c} /></>,
  light: (c) => <><circle cx="50" cy="44" r="20" fill={c} opacity=".85" /><rect x="42" y="64" width="16" height="14" rx="3" fill={c} /><path d="M50 14 V20 M24 44 H30 M70 44 H76 M31 25 L35 29 M69 25 L65 29" stroke={c} strokeWidth="3" /></>,
  drop: (c) => <path d="M50 18 C62 38 70 50 70 60 A20 20 0 0 1 30 60 C30 50 38 38 50 18 Z" fill={c} opacity=".85" />,
  bottle: (c) => <><rect x="42" y="18" width="16" height="12" rx="2" fill={c} /><rect x="34" y="30" width="32" height="52" rx="8" fill={c} opacity=".8" /><rect x="40" y="46" width="20" height="18" rx="2" fill="#fff" opacity=".8" /></>,
  jar: (c) => <><rect x="28" y="34" width="44" height="12" rx="3" fill={c} /><rect x="30" y="46" width="40" height="34" rx="8" fill={c} opacity=".75" /></>,
  sun: (c) => <><circle cx="50" cy="50" r="16" fill={c} /><g stroke={c} strokeWidth="4" strokeLinecap="round"><path d="M50 18 V26 M50 74 V82 M18 50 H26 M74 50 H82 M27 27 L33 33 M67 67 L73 73 M27 73 L33 67 M67 33 L73 27" /></g></>,
  lips: (c) => <><rect x="40" y="46" width="20" height="36" rx="3" fill={c} opacity=".6" /><path d="M42 46 V30 L58 22 V46 Z" fill={c} /></>,
  book: (c) => <><rect x="28" y="18" width="44" height="64" rx="3" fill={c} opacity=".85" /><rect x="28" y="18" width="7" height="64" fill="#000" opacity=".15" /><path d="M42 34 H64 M42 42 H58" stroke="#fff" strokeWidth="3" /></>,
};

const byCategory: Record<string, string> = {
  shelter: "tent", sleep: "bag", packs: "pack", cooking: "flame", lighting: "light", water: "drop",
  skincare: "bottle", suncare: "sun", makeup: "lips",
};

function iconFor(category: string, name: string): Icon {
  const key = byCategory[category.toLowerCase()];
  if (key) return icons[key];
  if (/cream|balm/i.test(name)) return icons.jar;
  return icons.book; // Kestrel's categories are all books
}

export function ProductArt({ category, name, color, size = "md" }: { category: string; name: string; color: string; size?: "sm" | "md" | "lg" }) {
  const draw = iconFor(category, name);
  return (
    <div className={`product-art art-${size}`} style={{ background: `${color}14` }} aria-hidden="true">
      <svg viewBox="0 0 100 100" role="presentation">{draw(color)}</svg>
    </div>
  );
}
