import { create } from 'zustand'

interface NavSectionStore {
  /** The one menu section whose pages are listed, or null when every section is closed. */
  openSection: string | null
  /** Open a section and close the one that was open, or close it when it is already open. */
  toggleSection: (label: string) => void
  closeSections: () => void
}

/**
 * Kept outside the frame because some pages draw a frame of their own, and the
 * section a trader is working in must not close on the way to them. Not saved:
 * a reload starts with every section closed.
 */
export const useNavSectionStore = create<NavSectionStore>((set) => ({
  openSection: null,
  toggleSection: (label) =>
    set((state) => ({ openSection: state.openSection === label ? null : label })),
  closeSections: () => set({ openSection: null }),
}))
