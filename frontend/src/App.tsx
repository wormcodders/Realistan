import React, { useState, useEffect, useCallback } from 'react';
import { Episode, GlobalCharacter, TokenStatus, ProviderModule, StorageSettingsStatus, AuthStatus } from './types';
import { api } from './api/client';
import { Header } from './components/Header';
import { EpisodeDashboard } from './components/EpisodeDashboard';
import { EpisodeStudio } from './components/EpisodeStudio';
import { TokenManagerModal } from './components/TokenManagerModal';
import { ModuleManagerModal } from './components/ModuleManagerModal';
import { StorageSettingsModal } from './components/StorageSettingsModal';
import { GlobalCastModal } from './components/GlobalCastModal';
import { LoginPage } from './components/LoginPage';

export function App() {
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [episodes, setEpisodes] = useState<Episode[]>([]);
  const [globalCast, setGlobalCast] = useState<GlobalCharacter[]>([]);
  const [activeEpisodeId, setActiveEpisodeId] = useState<string | null>(null);
  const [tokenStatuses, setTokenStatuses] = useState<TokenStatus[]>([]);
  const [modules, setModules] = useState<ProviderModule[]>([]);
  const [storageStatus, setStorageStatus] = useState<StorageSettingsStatus | null>(null);
  const [showGlobalCastModal, setShowGlobalCastModal] = useState(false);
  const [showTokenModal, setShowTokenModal] = useState(false);
  const [showModuleModal, setShowModuleModal] = useState(false);
  const [showStorageModal, setShowStorageModal] = useState(false);
  const [loading, setLoading] = useState(true);

  const fetchData = useCallback(async () => {
    try {
      const [eps, gCast, tokens, mods, storage] = await Promise.all([
        api.listEpisodes(),
        api.listGlobalCast(),
        api.getTokenStatus(),
        api.listModules(),
        api.getStorageSettings(),
      ]);
      setEpisodes(eps);
      setGlobalCast(gCast);
      setTokenStatuses(tokens);
      setModules(mods);
      setStorageStatus(storage);
    } catch (err) {
      console.error("Failed to load initial studio data:", err);
    } finally {
      setLoading(false);
    }
  }, []);

  const verifySessionAndLoad = useCallback(async () => {
    setLoading(true);
    setAuthError(null);
    try {
      const status = await api.getAuthStatus();
      setAuthStatus(status);
      if (status.authenticated) {
        await fetchData();
      } else {
        setEpisodes([]);
        setActiveEpisodeId(null);
        setLoading(false);
      }
    } catch (err: any) {
      console.error("Failed to verify studio access status:", err);
      setAuthStatus({
        authenticated: false,
        auth_required: true,
        password_configured: true,
        on_render: false,
      });
      setAuthError(err?.response?.data?.detail || "Unable to verify studio access. Please sign in.");
      setLoading(false);
    }
  }, [fetchData]);

  useEffect(() => {
    api.setUnauthorizedHandler(() => {
      setAuthStatus((prev) => ({
        authenticated: false,
        auth_required: true,
        password_configured: prev?.password_configured ?? true,
        on_render: prev?.on_render ?? false,
      }));
      setAuthError("Your session has expired. Please enter the admin password again.");
      setEpisodes([]);
      setActiveEpisodeId(null);
    });
    verifySessionAndLoad();
    return () => {
      api.setUnauthorizedHandler(null);
    };
  }, [verifySessionAndLoad]);

  useEffect(() => {
    if (!authStatus?.authenticated) return;
    // Poll token pool status every 10 seconds to keep header badge fresh
    const tokenInterval = setInterval(() => {
      api.getTokenStatus().then(setTokenStatuses).catch(() => {});
    }, 10000);
    return () => clearInterval(tokenInterval);
  }, [authStatus?.authenticated]);

  const handleLogout = async () => {
    await api.logout();
    setEpisodes([]);
    setActiveEpisodeId(null);
    setAuthError(null);
    setAuthStatus((prev) => ({
      authenticated: false,
      auth_required: prev?.auth_required ?? true,
      password_configured: prev?.password_configured ?? true,
      on_render: prev?.on_render ?? false,
    }));
  };

  const handleOpenTokenManager = () => {
    api.getTokenStatus().then(setTokenStatuses).catch(() => {});
    setShowTokenModal(true);
  };

  if (authStatus === null) {
    return (
      <div className="min-h-screen bg-[#0B0F19] text-slate-400 flex items-center justify-center text-sm">
        Checking studio access...
      </div>
    );
  }

  if (!authStatus.authenticated) {
    return (
      <LoginPage
        passwordConfigured={authStatus.password_configured}
        onRender={authStatus.on_render}
        initialError={authError}
        onLoginSuccess={verifySessionAndLoad}
      />
    );
  }

  const activeEpisode = episodes.find(e => e.id === activeEpisodeId);

  return (
    <div className="min-h-screen bg-[#0B0F19] text-slate-100 flex flex-col">
      <Header
        tokenStatuses={tokenStatuses}
        storageStatus={storageStatus}
        globalCastCount={globalCast.length}
        onOpenGlobalCast={() => setShowGlobalCastModal(true)}
        onOpenTokenManager={handleOpenTokenManager}
        onOpenModuleManager={() => setShowModuleModal(true)}
        onOpenStorageSettings={() => setShowStorageModal(true)}
        onBackToDashboard={activeEpisode ? () => setActiveEpisodeId(null) : undefined}
        activeEpisodeTitle={activeEpisode?.title}
        authRequired={authStatus.auth_required}
        onLogout={handleLogout}
      />

      <div className="flex-1">
        {loading ? (
          <div className="flex items-center justify-center py-24 text-slate-500 text-sm">
            Loading Realistan Studio...
          </div>
        ) : activeEpisode ? (
          <EpisodeStudio
            episode={activeEpisode}
            globalCast={globalCast}
            onOpenGlobalCast={() => setShowGlobalCastModal(true)}
            onRefresh={fetchData}
            onBackToDashboard={() => setActiveEpisodeId(null)}
            onOpenModuleManager={() => setShowModuleModal(true)}
          />
        ) : (
          <EpisodeDashboard
            episodes={episodes}
            onSelectEpisode={(ep) => setActiveEpisodeId(ep.id)}
            onRefresh={fetchData}
          />
        )}
      </div>

      <GlobalCastModal
        isOpen={showGlobalCastModal}
        onClose={() => setShowGlobalCastModal(false)}
        globalCast={globalCast}
        onRefresh={fetchData}
        activeEpisodeId={activeEpisode?.id}
        activeEpisodeTitle={activeEpisode?.title}
        episodeCharacters={activeEpisode?.characters}
      />

      <TokenManagerModal
        isOpen={showTokenModal}
        onClose={() => setShowTokenModal(false)}
        tokenStatuses={tokenStatuses}
        onRefresh={fetchData}
      />

      <ModuleManagerModal
        isOpen={showModuleModal}
        onClose={() => setShowModuleModal(false)}
        modules={modules}
        onRefresh={fetchData}
      />

      <StorageSettingsModal
        isOpen={showStorageModal}
        onClose={() => setShowStorageModal(false)}
        storageStatus={storageStatus}
        onRefresh={fetchData}
      />
    </div>
  );
}

export default App;
