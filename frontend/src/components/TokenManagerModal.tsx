import React, { useState, useEffect, useCallback } from 'react';
import { X, KeyRound, CheckCircle, RefreshCw, Clock, RotateCcw, AlertTriangle, Activity, Plus, Trash2 } from 'lucide-react';
import { TokenStatus } from '../types';
import { api } from '../api/client';

interface TokenManagerModalProps {
  isOpen: boolean;
  onClose: () => void;
  tokenStatuses: TokenStatus[];
  onRefresh: () => void;
}

export const TokenManagerModal: React.FC<TokenManagerModalProps> = ({
  isOpen,
  onClose,
  tokenStatuses,
  onRefresh
}) => {
  const [tokens, setTokens] = useState<TokenStatus[]>(tokenStatuses);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [resettingAll, setResettingAll] = useState(false);
  const [resettingHash, setResettingHash] = useState<string | null>(null);
  const [newTokensText, setNewTokensText] = useState('');
  const [isAddingTokens, setIsAddingTokens] = useState(false);
  const [deletingHash, setDeletingHash] = useState<string | null>(null);
  const [confirmDeleteHash, setConfirmDeleteHash] = useState<string | null>(null);
  const [tokenActionMsg, setTokenActionMsg] = useState<string | null>(null);
  const [tokenErrorMsg, setTokenErrorMsg] = useState<string | null>(null);

  // Sync with prop when prop changes
  useEffect(() => {
    if (tokenStatuses) {
      setTokens(tokenStatuses);
    }
  }, [tokenStatuses]);

  // Fetch fresh status from backend
  const fetchStatus = useCallback(async (showLoading = false) => {
    try {
      if (showLoading) setIsRefreshing(true);
      const data = await api.getTokenStatus();
      setTokens(data);
    } catch (err) {
      console.error("Failed to fetch HF token status:", err);
    } finally {
      if (showLoading) setIsRefreshing(false);
    }
  }, []);

  // Poll status while modal is open (every 3 seconds)
  useEffect(() => {
    if (!isOpen) return;
    
    fetchStatus(false);

    const interval = setInterval(() => {
      fetchStatus(false);
    }, 3000);

    return () => clearInterval(interval);
  }, [isOpen, fetchStatus]);

  // Handle ESC key to close
  useEffect(() => {
    if (!isOpen) return;

    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        onClose();
      }
    };

    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const handleResetAll = async () => {
    try {
      setResettingAll(true);
      await api.resetTokens();
      await fetchStatus(false);
      onRefresh();
    } catch (err) {
      console.error("Failed to reset token cooldowns:", err);
    } finally {
      setResettingAll(false);
    }
  };

  const handleResetSingle = async (tokenHash?: string) => {
    if (!tokenHash) return;
    try {
      setResettingHash(tokenHash);
      await api.resetSingleToken(tokenHash);
      await fetchStatus(false);
      onRefresh();
    } catch (err) {
      console.error(`Failed to reset token ${tokenHash}:`, err);
    } finally {
      setResettingHash(null);
    }
  };

  const handleAddTokens = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newTokensText.trim()) return;
    setIsAddingTokens(true);
    setTokenActionMsg(null);
    setTokenErrorMsg(null);
    try {
      const res = await api.addTokens(newTokensText);
      setNewTokensText('');
      setTokenActionMsg(
        `Saved ${res.added} token(s) to database${res.skipped > 0 ? ` (${res.skipped} duplicate skipped)` : ''}.`
      );
      await fetchStatus(false);
      onRefresh();
    } catch (err: any) {
      setTokenErrorMsg(err?.response?.data?.detail || 'Failed to add Hugging Face tokens');
    } finally {
      setIsAddingTokens(false);
    }
  };

  const handleDeleteToken = async (tokenHash?: string) => {
    if (!tokenHash) return;
    if (confirmDeleteHash !== tokenHash) {
      setConfirmDeleteHash(tokenHash);
      return;
    }
    setDeletingHash(tokenHash);
    setConfirmDeleteHash(null);
    setTokenActionMsg(null);
    setTokenErrorMsg(null);
    try {
      await api.deleteToken(tokenHash);
      await fetchStatus(false);
      onRefresh();
    } catch (err: any) {
      setTokenErrorMsg(err?.response?.data?.detail || 'Failed to delete token');
    } finally {
      setDeletingHash(null);
    }
  };

  const formatSeconds = (sec: number) => {
    if (sec <= 0) return '0m';
    const hours = Math.floor(sec / 3600);
    const minutes = Math.floor((sec % 3600) / 60);
    const seconds = sec % 60;
    if (hours > 0) {
      return `${hours}h ${minutes}m`;
    }
    return `${minutes}m ${seconds}s`;
  };

  const hasAnyCooldownInPool = tokens.some(t => 
    t.is_exhausted || 
    t.services?.image?.is_exhausted || 
    t.services?.tts?.is_exhausted || 
    t.services?.sfx?.is_exhausted
  );

  const activeCount = tokens.filter(t => !t.is_exhausted && !t.has_cooldown).length;
  const exhaustedCount = tokens.filter(t => t.is_exhausted || t.has_cooldown).length;
  const totalCount = tokens.length;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 bg-black/80 backdrop-blur-sm transition-all"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          onClose();
        }
      }}
    >
      <div
        className="bg-[#121826] border border-slate-800 rounded-2xl w-full max-w-xl max-h-[85vh] flex flex-col shadow-2xl overflow-hidden animate-in fade-in zoom-in-95 duration-150"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Header - Fixed */}
        <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between flex-shrink-0 bg-[#121826]">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center">
              <KeyRound className="w-4 h-4 text-cyan-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h3 className="font-bold text-white text-base">Hugging Face Token Pool</h3>
                {totalCount > 0 && (
                  <span
                    className={`text-[11px] font-semibold px-2 py-0.5 rounded-full border ${
                      exhaustedCount === 0
                        ? 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30'
                        : activeCount > 0
                        ? 'bg-amber-500/10 text-amber-400 border-amber-500/30'
                        : 'bg-rose-500/10 text-rose-400 border-rose-500/30'
                    }`}
                  >
                    {activeCount}/{totalCount} Active
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-400">
                Drain-first sticky tokens & isolated per-service quotas
              </p>
            </div>
          </div>

          <div className="flex items-center gap-1.5">
            <button
              onClick={() => fetchStatus(true)}
              disabled={isRefreshing}
              title="Refresh status now"
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition disabled:opacity-50"
            >
              <RefreshCw className={`w-4 h-4 ${isRefreshing ? 'animate-spin text-cyan-400' : ''}`} />
            </button>
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
              title="Close modal (Esc)"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Content - Scrollable */}
        <div className="p-6 space-y-4 flex-1 overflow-y-auto min-h-0">
          <div className="bg-slate-900/60 border border-slate-800/80 rounded-xl p-3.5 text-xs text-slate-300 leading-relaxed space-y-1">
            <p>
              <strong className="text-cyan-400">Drain-First Token Management (Saved in Database):</strong> Single tasks stick to the primary token until quota exhaustion, then sequentially advance across tokens stored in Local SQLite / Supabase.
            </p>
            <p className="text-slate-400">
              <strong className="text-slate-300">Isolated Service Quotas:</strong> Heavy Image GPU cooldowns do NOT block lightweight Voice (TTS) or SFX. Parallel tasks dynamically branch to idle tokens.
            </p>
          </div>

          <form onSubmit={handleAddTokens} className="bg-slate-900/50 border border-slate-800 rounded-xl p-3.5 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <label className="text-xs font-semibold text-slate-200">
                Add Hugging Face Tokens (Saved in Local DB / Supabase)
              </label>
              <span className="text-[10px] text-slate-500">Comma or newline separated</span>
            </div>
            <div className="flex flex-col sm:flex-row gap-2">
              <textarea
                rows={2}
                value={newTokensText}
                onChange={e => setNewTokensText(e.target.value)}
                placeholder="Paste hf_... tokens here (one per line or comma-separated)"
                className="flex-1 px-3 py-2 rounded-lg bg-slate-950 border border-slate-800 text-xs font-mono text-white placeholder:text-slate-600 focus:outline-none focus:border-cyan-500 resize-y"
              />
              <button
                type="submit"
                disabled={isAddingTokens || !newTokensText.trim()}
                className="px-3.5 py-2 rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white text-xs font-semibold flex items-center justify-center gap-1.5 transition disabled:opacity-40 disabled:cursor-not-allowed shrink-0"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>{isAddingTokens ? 'Saving...' : 'Save Tokens'}</span>
              </button>
            </div>
            {tokenActionMsg && (
              <p className="text-[11px] text-emerald-400">{tokenActionMsg}</p>
            )}
            {tokenErrorMsg && (
              <p className="text-[11px] text-rose-400">{tokenErrorMsg}</p>
            )}
          </form>

          <div className="space-y-2.5">
            {tokens.length === 0 ? (
              <div className="text-center py-10 px-4 bg-slate-900/20 border border-dashed border-slate-800 rounded-xl">
                <AlertTriangle className="w-8 h-8 text-slate-500 mx-auto mb-2" />
                <p className="text-sm font-medium text-slate-300">No Hugging Face Tokens in Database</p>
                <p className="text-xs text-slate-500 mt-1">
                  Paste one or more HF tokens above to save them in Local SQLite / Supabase for dedicated GPU quota rotation.
                </p>
              </div>
            ) : (
              tokens.map((t, idx) => {
                const tokenHasCooldown = t.is_exhausted || 
                  Boolean(t.services?.image?.is_exhausted) || 
                  Boolean(t.services?.tts?.is_exhausted) || 
                  Boolean(t.services?.sfx?.is_exhausted);

                const isInFlight = (t.in_flight || 0) > 0;

                return (
                  <div
                    key={t.token_hash || idx}
                    className={`rounded-xl p-3.5 border transition-all ${
                      t.is_exhausted
                        ? 'bg-amber-950/20 border-amber-500/30'
                        : tokenHasCooldown
                        ? 'bg-slate-900/50 border-amber-500/20'
                        : 'bg-slate-900/40 border-slate-800 hover:border-slate-700'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-3">
                      <div className="flex items-center gap-3">
                        <div
                          className={`w-3 h-3 rounded-full flex-shrink-0 ${
                            t.is_exhausted 
                              ? 'bg-rose-400 animate-pulse' 
                              : tokenHasCooldown
                              ? 'bg-amber-400'
                              : 'bg-emerald-400 shadow-sm shadow-emerald-400/50'
                          }`}
                        />
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-mono text-sm font-semibold text-slate-200">
                              {t.masked_token}
                            </span>
                            {typeof t.pool_order === 'number' && (
                              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                                {t.pool_order === 0 ? '#1 Primary' : `#${t.pool_order + 1}`}
                              </span>
                            )}
                            {isInFlight && (
                              <span className="text-[10px] font-semibold px-2 py-0.5 rounded-full bg-cyan-500/20 text-cyan-300 border border-cyan-500/30 flex items-center gap-1 animate-pulse">
                                <Activity className="w-3 h-3 text-cyan-400" />
                                In Use ({t.in_flight})
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-400 flex items-center gap-2 mt-0.5">
                            <span>Success: <strong className="text-slate-300">{t.success_count}</strong></span>
                            <span>•</span>
                            <span>Failures: <strong className="text-slate-300">{t.failure_count}</strong></span>
                            {t.last_used_at && (
                              <>
                                <span>•</span>
                                <span className="text-slate-500">
                                  Last used {new Date(t.last_used_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}
                                </span>
                              </>
                            )}
                          </div>
                        </div>
                      </div>

                      <div className="flex items-center gap-2 flex-shrink-0">
                        {t.is_exhausted ? (
                          <>
                            <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-rose-500/10 border border-rose-500/30 text-rose-400 text-xs font-medium">
                              <Clock className="w-3.5 h-3.5" />
                              <span>In {formatSeconds(t.remaining_seconds)}</span>
                            </div>
                            {t.token_hash && (
                              <button
                                onClick={() => handleResetSingle(t.token_hash)}
                                disabled={resettingHash === t.token_hash}
                                title="Reset cooldown for this token"
                                className="px-2.5 py-1 text-xs font-medium rounded-md bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-300 transition flex items-center gap-1 disabled:opacity-50"
                              >
                                <RotateCcw className={`w-3 h-3 ${resettingHash === t.token_hash ? 'animate-spin' : ''}`} />
                                <span>Replenish</span>
                              </button>
                            )}
                          </>
                        ) : tokenHasCooldown ? (
                          <>
                            <div className="flex items-center gap-1.5 px-2 py-0.5 rounded-md bg-amber-500/10 border border-amber-500/20 text-amber-400 text-xs font-medium">
                              <span>Partial Cooldown</span>
                            </div>
                            {t.token_hash && (
                              <button
                                onClick={() => handleResetSingle(t.token_hash)}
                                disabled={resettingHash === t.token_hash}
                                title="Reset cooldown for this token"
                                className="px-2.5 py-1 text-xs font-medium rounded-md bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/40 text-amber-300 transition flex items-center gap-1 disabled:opacity-50"
                              >
                                <RotateCcw className={`w-3 h-3 ${resettingHash === t.token_hash ? 'animate-spin' : ''}`} />
                                <span>Replenish</span>
                              </button>
                            )}
                          </>
                        ) : (
                          <div className="flex items-center gap-1.5 px-2.5 py-1 rounded-md bg-emerald-500/10 border border-emerald-500/30 text-emerald-400 text-xs font-medium">
                            <CheckCircle className="w-3.5 h-3.5" />
                            <span>Ready & Active</span>
                          </div>
                        )}
                        {t.token_hash && (
                          <button
                            onClick={() => handleDeleteToken(t.token_hash)}
                            disabled={deletingHash === t.token_hash}
                            title={confirmDeleteHash === t.token_hash ? 'Click again to delete token from DB' : 'Remove token from database'}
                            className={`px-2 py-1 text-xs font-medium rounded-md border transition flex items-center gap-1 disabled:opacity-50 ${
                              confirmDeleteHash === t.token_hash
                                ? 'bg-rose-500/20 border-rose-500/50 text-rose-300 hover:bg-rose-500/30'
                                : 'bg-slate-800/70 border-slate-700/70 text-slate-400 hover:text-rose-300 hover:border-rose-500/40'
                            }`}
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                            {confirmDeleteHash === t.token_hash && <span>Confirm</span>}
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Per-Service Health Breakdown */}
                    {t.services && (
                      <div className="flex flex-wrap items-center gap-1.5 mt-2.5 pt-2 border-t border-slate-800/60 text-[10px]">
                        <span className="text-slate-500 font-medium mr-1">Services:</span>
                        
                        {/* Image Quota */}
                        <span className={`px-2 py-0.5 rounded border font-medium ${
                          t.services.image.is_exhausted
                            ? 'bg-amber-500/10 border-amber-500/30 text-amber-400'
                            : 'bg-slate-800/80 border-slate-700/60 text-slate-300'
                        }`}>
                          🖼️ Image: {t.services.image.is_exhausted ? `Cooldown (${formatSeconds(t.services.image.remaining_seconds)})` : 'Ready'}
                        </span>

                        {/* TTS Quota */}
                        <span className={`px-2 py-0.5 rounded border font-medium ${
                          t.services.tts.is_exhausted
                            ? 'bg-amber-500/10 border-amber-500/30 text-amber-400'
                            : 'bg-slate-800/80 border-slate-700/60 text-slate-300'
                        }`}>
                          🎙️ TTS: {t.services.tts.is_exhausted ? `Cooldown (${formatSeconds(t.services.tts.remaining_seconds)})` : 'Ready'}
                        </span>

                        {/* SFX Quota */}
                        <span className={`px-2 py-0.5 rounded border font-medium ${
                          t.services.sfx.is_exhausted
                            ? 'bg-amber-500/10 border-amber-500/30 text-amber-400'
                            : 'bg-slate-800/80 border-slate-700/60 text-slate-300'
                        }`}>
                          🔊 SFX: {t.services.sfx.is_exhausted ? `Cooldown (${formatSeconds(t.services.sfx.remaining_seconds)})` : 'Ready'}
                        </span>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Footer - Fixed */}
        <div className="px-6 py-4 border-t border-slate-800 bg-slate-900/60 flex items-center justify-between flex-shrink-0">
          <button
            onClick={handleResetAll}
            disabled={resettingAll || !hasAnyCooldownInPool}
            className="flex items-center gap-2 px-3.5 py-2 text-xs font-medium rounded-lg bg-slate-800 hover:bg-slate-750 border border-slate-700 text-slate-200 transition disabled:opacity-40 disabled:cursor-not-allowed"
          >
            <RotateCcw className={`w-3.5 h-3.5 ${resettingAll ? 'animate-spin text-cyan-400' : ''}`} />
            <span>Reset All Cooldowns</span>
          </button>

          <button
            onClick={onClose}
            className="px-5 py-2 text-xs font-semibold rounded-lg bg-cyan-500 hover:bg-cyan-400 text-white transition shadow-lg shadow-cyan-500/20"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};

