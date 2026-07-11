import { Navigate, Route, Routes } from "react-router-dom";
import AdminPage from "./pages/AdminPage";
import DashboardPage from "./pages/DashboardPage";
import DocsPage from "./pages/DocsPage";
import NewStudyPage from "./pages/NewStudyPage";
import StudyPage from "./pages/StudyPage";
import { BrandSetupPage } from "./pages/admin/BrandSetupPage";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<DashboardPage />} />
      <Route path="/admin" element={<AdminPage />} />
      <Route path="/studies/new" element={<NewStudyPage />} />
      <Route path="/studies/:id" element={<StudyPage />} />
      <Route path="/admin/brand" element={<BrandSetupPage />} />
      <Route path="/docs" element={<DocsPage />} />
      <Route path="/submissions/:id" element={<Navigate to="/" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
