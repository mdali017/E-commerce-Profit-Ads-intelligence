import type { MouseEvent } from "react";

/**
 * Spread onto a modal/drawer overlay so pressing the dark area outside the panel closes it.
 * Uses mousedown on the overlay itself, so selecting text inside the panel and releasing the
 * mouse outside never closes it by accident.
 */
export function backdropClose(onClose: () => void) {
  return {
    onMouseDown: (e: MouseEvent<HTMLElement>) => {
      if (e.target === e.currentTarget) onClose();
    },
  };
}
