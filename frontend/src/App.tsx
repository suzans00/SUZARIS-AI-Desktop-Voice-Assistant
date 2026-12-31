import { AnimatePresence, motion, MotionConfig } from 'framer-motion'
import { useEffect } from 'react'
import { ConfirmDialog } from './components/ConfirmDialog'
import { Notices } from './components/Notices'
import { TopBar } from './components/TopBar'
import { startAssistant, useAssistant } from './hooks/useAssistant'
import ActivityPage from './pages/ActivityPage'
import ConversationsPage from './pages/ConversationsPage'
import FilesPage from './pages/FilesPage'
import Home from './pages/Home'
import PlannerPage from './pages/PlannerPage'
import SettingsPage from './pages/SettingsPage'
import SystemPage from './pages/SystemPage'

const PAGES = {
  home: Home, conversations: ConversationsPage, files: FilesPage, planner: PlannerPage, activity: ActivityPage,
  system: SystemPage, settings: SettingsPage,
}

export default function App() {
  const view = useAssistant((s) => s.view)
  useEffect(startAssistant, [])
  const Page = PAGES[view]
  return (
    <MotionConfig reducedMotion="user">
      <div className="flex h-full flex-col">
        <TopBar />
        <AnimatePresence mode="wait" initial={false}>
          <motion.main key={view} className="min-h-0 flex-1" initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0 }} transition={{ duration: 0.16 }}>
            <Page />
          </motion.main>
        </AnimatePresence>
      </div>
      <Notices />
      <ConfirmDialog />
    </MotionConfig>
  )
}
