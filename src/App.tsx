import { useEffect } from 'react';
import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Toaster } from 'sonner';
import { ErrorBoundary } from './components/ui/ErrorBoundary';
import { CommandPalette } from './components/ui/CommandPalette';
import { ProtectedRoute, PublicAuthRoute } from './components/auth/ProtectedRoute';
import { DashboardLayout } from './layouts/DashboardLayout';
import { LandingPage } from './pages/LandingPage';
import { AuthPage } from './pages/AuthPage';
import { LegalPage } from './pages/LegalPage';
import { DashboardOverview } from './pages/DashboardOverview';
import { NewsEditorialPage } from './pages/NewsEditorialPage';
import { SourcesPage } from './pages/SourcesPage';
import { TemplateStudioPage } from './pages/TemplateStudioPage';
import { VideoStudioPage } from './pages/VideoStudioPage';
import { MediaLibraryPage } from './pages/MediaLibraryPage';
import { CalendarPage } from './pages/CalendarPage';
import { AutomationBuilderPage } from './pages/AutomationBuilderPage';
import { InstagramPage } from './pages/InstagramPage';
import { BrandKitPage } from './pages/BrandKitPage';
import { AnalyticsPage } from './pages/AnalyticsPage';
import { SettingsPage } from './pages/SettingsPage';
import { useAppStore } from './stores/useAppStore';

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
    },
  },
});

function AppShell() {
  const initializeAuth = useAppStore((s) => s.initializeAuth);

  useEffect(() => {
    initializeAuth();
  }, [initializeAuth]);

  return (
    <BrowserRouter>
      <CommandPalette />
      <Routes>
        <Route path="/" element={<LandingPage />} />
        <Route
          path="/login"
          element={
            <PublicAuthRoute>
              <AuthPage mode="login" />
            </PublicAuthRoute>
          }
        />
        <Route
          path="/signup"
          element={
            <PublicAuthRoute>
              <AuthPage mode="signup" />
            </PublicAuthRoute>
          }
        />
        <Route path="/privacy" element={<LegalPage type="privacy" />} />
        <Route path="/terms" element={<LegalPage type="terms" />} />
        <Route path="/data-deletion" element={<LegalPage type="deletion" />} />
        <Route path="/contact" element={<LegalPage type="contact" />} />

        <Route element={<ProtectedRoute />}>
          <Route path="/app" element={<DashboardLayout />}>
            <Route index element={<DashboardOverview />} />
            <Route path="news" element={<NewsEditorialPage />} />
            <Route path="sources" element={<SourcesPage />} />
            <Route path="templates" element={<TemplateStudioPage />} />
            <Route path="videos" element={<VideoStudioPage />} />
            <Route path="media" element={<MediaLibraryPage />} />
            <Route path="calendar" element={<CalendarPage />} />
            <Route path="automation" element={<AutomationBuilderPage />} />
            <Route path="instagram" element={<InstagramPage />} />
            <Route path="brand-kit" element={<BrandKitPage />} />
            <Route path="analytics" element={<AnalyticsPage />} />
            <Route path="settings" element={<SettingsPage />} />
          </Route>
        </Route>

        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
      <Toaster position="bottom-right" richColors />
    </BrowserRouter>
  );
}

export default function App() {
  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <AppShell />
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
