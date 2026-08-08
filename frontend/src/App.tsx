import { Route, Routes } from "react-router-dom"
import Layout from "./components/Layout"
import InboxPage from "./features/feedback/InboxPage"
import SubmitFeedbackPage from "./features/feedback/SubmitFeedbackPage"
import FeedbackDetailPage from "./features/feedback/FeedbackDetailPage"
import UntriagedQueuePage from "./features/feedback/UntriagedQueuePage"
import DashboardPage from "./features/feedback/DashboardPage"

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<InboxPage />} />
        <Route path="/new" element={<SubmitFeedbackPage />} />
        <Route path="/queue" element={<UntriagedQueuePage />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route path="/feedback/:id" element={<FeedbackDetailPage />} />
      </Route>
    </Routes>
  )
}
