import { Route, Routes } from "react-router-dom";
import DashboardPage from "./pages/DashboardPage";
import SubmissionPage from "./pages/SubmissionPage";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route path="/submissions/:id" element={<SubmissionPage />} />
      <Route path="*" element={<DashboardPage />} />
    </Routes>
  );
}
