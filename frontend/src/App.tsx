import { NavLink, Route, Routes } from "react-router-dom";
import { ErrorBoundary } from "./ErrorBoundary";
import ExplorerPage from "./pages/ExplorerPage";
import ProjectsPage from "./pages/ProjectsPage";
import MemoryPage from "./pages/MemoryPage";
import NotFoundPage from "./pages/NotFoundPage";

export default function App() {
  return (
    <ErrorBoundary>
      <div className="layout">
        <nav className="topnav">
          <strong style={{ color: "var(--text)" }}>Code Sherpa</strong>
          <NavLink to="/" className={({ isActive }) => (isActive ? "active" : "")} end>
            Explorer
          </NavLink>
          <NavLink to="/projects" className={({ isActive }) => (isActive ? "active" : "")}>
            Projects
          </NavLink>
          <NavLink to="/memory" className={({ isActive }) => (isActive ? "active" : "")}>
            Memory
          </NavLink>
        </nav>
        <Routes>
          <Route path="/" element={<ExplorerPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </div>
    </ErrorBoundary>
  );
}
