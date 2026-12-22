import React from 'react';
import { Film, KeyRound, ArrowLeft, Boxes, Settings, LogOut, Users } from 'lucide-react';
import { TokenStatus, StorageSettingsStatus } from '../types';

interface HeaderProps {
  tokenStatuses: TokenStatus[];
  storageStatus: StorageSettingsStatus | null;
  globalCastCount?: number;
  onOpenGlobalCast: () => void;
  onOpenTokenManager: () => void;
  onOpenModuleManager: () => void;
  onOpenStorageSettings: () => void;
  onBackToDashboard?: () => void;
  activeEpisodeTitle?: string;
  authRequired?: boolean;
  onLogout?: () => void;
}

export const Header: React.FC<HeaderProps> = ({
  tokenStatuses,
  storageStatus,
  globalCastCount = 0,
  onOpenGlobalCast,
  onOpenTokenManager,
  onOpenModuleManager,
  onOpenStorageSettings,
  onBackToDashboard,
  activeEpisodeTitle,
  authRequired = false,
  onLogout,
}) => {
  const exhaustedCount = tokenStatuses.filter(t => t.is_exhausted || t.has_cooldown).length;
  const totalCount = tokenStatuses.length;
  const allExhausted = totalCount > 0 && exhaustedCount === totalCount;
  const needsCatboxHash = Boolean(
    storageStatus &&
      (storageStatus.media_storage_mode === 'catbox' ||
        storageStatus.media_storage_mode === 'local_catbox') &&
      !storageStatus.catbox_ready
  );

  return (
    <header className="border-b border-slate-800 bg-[#0B0F19]/90 backdrop-blur-md sticky top-0 z-50 px-6 py-3.5">
      <div className="max-w-7xl mx-auto flex items-center justify-between">
        {/* Brand / Navigation */}
        <div className="flex items-center gap-4">
          {activeEpisodeTitle && onBackToDashboard && (
            <button
              onClick={onBackToDashboard}
              className="p-1.5 rounded-lg bg-slate-800/80 hover:bg-slate-700 text-slate-300 hover:text-white transition flex items-center gap-1.5 text-xs font-medium"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>Episodes</span>
            </button>
          )}

          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-cyan-500 to-blue-600 flex items-center justify-center shadow-lg shadow-cyan-500/20">
              <Film className="w-5 h-5 text-white" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="font-extrabold text-base tracking-tight text-white">REALISTAN</span>
                <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 uppercase tracking-wider">
                  9:16 Portrait Studio
                </span>
              </div>
              <p className="text-xs text-slate-400 truncate max-w-xs md:max-w-md">
                {activeEpisodeTitle ? activeEpisodeTitle : "AI Story Video Production Pipeline"}
              </p>
            </div>
          </div>
        </div>

        {/* Right side: Settings, Modules, Token pool health & controls */}
        <div className="flex items-center gap-2.5">
          <button
            onClick={onOpenStorageSettings}
            title="Database & Catbox.moe Storage Settings"
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium transition shadow-sm ${
              needsCatboxHash
                ? 'border-amber-500/50 bg-amber-500/10 text-amber-300 hover:bg-amber-500/20'
                : 'border-slate-700 hover:border-cyan-500/40 bg-slate-800/80 hover:bg-slate-750 text-slate-200 hover:text-white'
            }`}
          >
            <Settings className={`w-3.5 h-3.5 ${needsCatboxHash ? 'text-amber-400' : 'text-indigo-400'}`} />
            <span>
              {storageStatus
                ? `${storageStatus.database_mode === 'supabase' ? 'Supabase' : 'Local DB'}${
                    storageStatus.media_storage_mode === 'local_catbox'
                      ? ' + Mirror Sync'
                      : storageStatus.media_storage_mode === 'catbox'
                        ? ' + Catbox'
                        : ''
                  }`
                : 'Settings'}
            </span>
            {needsCatboxHash && (
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
            )}
          </button>

          <button
            onClick={onOpenGlobalCast}
            title="Manage studio-wide reusable characters"
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-700 hover:border-cyan-500/40 bg-slate-800/80 hover:bg-slate-750 text-slate-200 hover:text-white text-xs font-medium transition shadow-sm"
          >
            <Users className="w-3.5 h-3.5 text-emerald-400" />
            <span>Global Cast ({globalCastCount})</span>
          </button>

          <button
            onClick={onOpenModuleManager}
            className="flex items-center gap-2 px-3 py-1.5 rounded-lg border border-slate-700 hover:border-cyan-500/40 bg-slate-800/80 hover:bg-slate-750 text-slate-200 hover:text-white text-xs font-medium transition shadow-sm"
          >
            <Boxes className="w-3.5 h-3.5 text-cyan-400" />
            <span>AI Modules</span>
          </button>

          <button
            onClick={onOpenTokenManager}
            className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-xs font-medium transition ${
              allExhausted
                ? 'bg-rose-500/10 text-rose-400 border-rose-500/30 hover:bg-rose-500/20'
                : exhaustedCount > 0
                ? 'bg-amber-500/10 text-amber-400 border-amber-500/30 hover:bg-amber-500/20'
                : 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30 hover:bg-emerald-500/20'
            }`}
          >
            <KeyRound className="w-3.5 h-3.5" />
            <span>
              HF Tokens: {totalCount > 0 ? (exhaustedCount > 0 ? `${totalCount - exhaustedCount}/${totalCount} Active (${exhaustedCount} Cooldown)` : `${totalCount}/${totalCount} Active`) : 'Public/Default'}
            </span>
            {exhaustedCount > 0 && (
              <span className="w-2 h-2 rounded-full bg-amber-400 animate-pulse" />
            )}
          </button>

          {authRequired && onLogout && (
            <button
              onClick={onLogout}
              title="Lock studio & log out"
              className="flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-slate-700 hover:border-rose-500/40 bg-slate-800/80 hover:bg-rose-500/10 text-slate-300 hover:text-rose-300 text-xs font-medium transition cursor-pointer"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Lock</span>
            </button>
          )}
        </div>
      </div>
    </header>
  );
};
