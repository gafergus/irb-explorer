import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import AdminPage from "./pages/AdminPage";
import LandingPage from "./pages/LandingPage";
import SignInPage from "./pages/SignInPage";
import ConsentPage from "./pages/ConsentPage";
import DashboardPage from "./pages/DashboardPage";
import DocsPage from "./pages/DocsPage";
import NewStudyPage from "./pages/NewStudyPage";
import StudyPage from "./pages/StudyPage";
import { BrandSetupPage } from "./pages/admin/BrandSetupPage";

export default function App() {
  return (
    <Routes>
      {/* Everything inside the shell shares one frame: nav, the corpus pin,
          the theme toggle, and a single content width. Pages render their own
          <PageHeader> and nothing else chrome-shaped. */}
      {/* The splash and sign-in stand alone — full-bleed, their own chrome. */}
      <Route path="/" element={<LandingPage />} />
      <Route path="/signin" element={<SignInPage />} />

      <Route element={<AppShell />}>
        <Route path="/studies" element={<DashboardPage />} />
        <Route path="/admin" element={<AdminPage />} />
        <Route path="/studies/new" element={<NewStudyPage />} />
        <Route path="/studies/:id" element={<StudyPage />} />
        <Route path="/docs" element={<DocsPage />} />
        {/* The Consent module's nav entry (`/consent`) leads here. The route
            is unconditional because the nav that reaches it is not: a module
            that is off contributes no entry, so nothing links here. Task 9
            makes the nav server-driven; until then this is a page you can
            only reach by typing the URL. */}
        <Route path="/consent" element={<ConsentPage />} />
      </Route>

      {/* The brand wizard stays OUTSIDE the shell deliberately: it previews an
          institution's colours live against :root, so the shell's own chrome
          would be re-skinned mid-preview and the comparison would be useless. */}
      <Route path="/admin/brand" element={<BrandSetupPage />} />

      <Route path="/submissions/:id" element={<Navigate to="/studies" replace />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
