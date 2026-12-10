import { create } from 'zustand'

export const STEPS = ['source', 'moments', 'composition', 'export'] as const
export type Step = (typeof STEPS)[number]
export type Screen = Step | 'editor' | 'library' | 'channels' | 'history' | 'settings'

/** Which step a screen belongs to (editor is part of composition). */
export function stepOf(screen: Screen): Step | null {
  if (screen === 'editor') return 'composition'
  return (STEPS as readonly string[]).includes(screen) ? (screen as Step) : null
}

interface NavigationStore {
  screen: Screen
  go(screen: Screen): void
}

export const useNavigation = create<NavigationStore>((set) => ({
  screen: 'source',
  go: (screen) => set({ screen }),
}))
