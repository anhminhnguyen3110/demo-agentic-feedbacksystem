import { Route, Routes } from "react-router-dom"
import SubmitFeedbackPage from "./features/feedback/SubmitFeedbackPage"
import FeedbackDetailPage from "./features/feedback/FeedbackDetailPage"

export default function App() {
  return (
    <div className="min-h-screen bg-gray-50 p-6">
      <Routes>
        <Route path="/" element={<SubmitFeedbackPage />} />
        <Route path="/feedback/:id" element={<FeedbackDetailPage />} />
      </Routes>
    </div>
  )
}
