import React, { useState, useEffect, useCallback } from 'react';
import {
  X,
  Database,
  Cloud,
  HardDrive,
  CheckCircle,
  AlertTriangle,
  RefreshCw,
  ArrowLeftRight,
  Eye,
  EyeOff,
  Lock,
  Settings,
  Trash2,
} from 'lucide-react';
import { StorageSettingsStatus, DatabaseMigrateResult } from '../types';
import { api } from '../api/client';

interface StorageSettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  storageStatus: StorageSettingsStatus | null;
  onRefresh: () => void;
}

export const StorageSettingsModal: React.FC<StorageSettingsModalProps> = ({
  isOpen,
  onClose,
  storageStatus,
  onRefresh,
}) => {
  const [status, setStatus] = useState<StorageSettingsStatus | null>(storageStatus);
  const [databaseMode, setDatabaseMode] = useState<'local' | 'supabase'>('local');
  const [supabaseUrl, setSupabaseUrl] = useState('');
  const [mediaStorageMode, setMediaStorageMode] = useState<'local' | 'local_catbox' | 'catbox'>('local');
  const [catboxUserhash, setCatboxUserhash] = useState('');
  const [adminKey, setAdminKey] = useState('');
  const [showSupabaseUrl, setShowSupabaseUrl] = useState(false);
  const [showUserhash, setShowUserhash] = useState(false);

  const [uploadMediaOnMigrate, setUploadMediaOnMigrate] = useState(true);
  const [switchAfterMigrate, setSwitchAfterMigrate] = useState(true);

  const [testingDb, setTestingDb] = useState(false);
  const [testingCatbox, setTestingCatbox] = useState(false);
  const [syncingCatbox, setSyncingCatbox] = useState(false);
  const [saving, setSaving] = useState(false);
  const [migrating, setMigrating] = useState(false);
  const [cleaning, setCleaning] = useState(false);

  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; message: string } | null>(null);
  const [migrateResult, setMigrateResult] = useState<DatabaseMigrateResult | null>(null);

  const loadSettings = useCallback(async () => {
    try {
      const fresh = await api.getStorageSettings();
      setStatus(fresh);
      setDatabaseMode(fresh.database_mode);
      setMediaStorageMode(fresh.media_storage_mode);
    } catch (err) {
      console.error('Failed loading storage settings:', err);
    }
  }, []);

  useEffect(() => {
    if (!isOpen) return;
    setFeedback(null);
    setMigrateResult(null);
    loadSettings();
  }, [isOpen, loadSettings]);

  useEffect(() => {
    if (storageStatus && !status) {
      setStatus(storageStatus);
      setDatabaseMode(storageStatus.database_mode);
      setMediaStorageMode(storageStatus.media_storage_mode);
    }
  }, [storageStatus, status]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  if (!isOpen) return null;

  const hasSavedOrEnteredHash = Boolean(catboxUserhash.trim() || status?.has_catbox_userhash);
  const hasSavedOrEnteredSupabase = Boolean(supabaseUrl.trim() || status?.has_supabase_url);

  const handleTestDb = async () => {
    setFeedback(null);
    if (databaseMode === 'supabase' && !hasSavedOrEnteredSupabase) {
      setFeedback({ type: 'error', message: 'Enter your Supabase PostgreSQL URL first.' });
      return;
    }
    setTestingDb(true);
    try {
      const res = await api.testDatabaseSettings({
        database_mode: databaseMode,
        supabase_db_url: supabaseUrl.trim() || undefined,
        admin_key: adminKey.trim() || undefined,
      });
      setFeedback({
        type: 'success',
        message: `Connected cleanly (${res.dialect}): ${res.masked_url}`,
      });
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Database connection failed.',
      });
    } finally {
      setTestingDb(false);
    }
  };

  const handleTestCatbox = async () => {
    setFeedback(null);
    if (!hasSavedOrEnteredHash) {
      setFeedback({
        type: 'error',
        message: 'CATBOX_USERHASH is mandatory. Enter your Catbox userhash before testing.',
      });
      return;
    }
    setTestingCatbox(true);
    try {
      const res = await api.testCatboxSettings({
        catbox_userhash: catboxUserhash.trim() || undefined,
        admin_key: adminKey.trim() || undefined,
      });
      setFeedback({
        type: 'success',
        message: `Catbox upload & delete verified (${res.deleted_remote ? 'remote delete OK' : 'uploaded'}).`,
      });
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Catbox test failed.',
      });
    } finally {
      setTestingCatbox(false);
    }
  };

  const handleSave = async () => {
    setFeedback(null);
    if (databaseMode === 'supabase' && !hasSavedOrEnteredSupabase) {
      setFeedback({ type: 'error', message: 'Supabase PostgreSQL URL is required for Supabase mode.' });
      return;
    }
    if ((mediaStorageMode === 'catbox' || mediaStorageMode === 'local_catbox') && !hasSavedOrEnteredHash) {
      setFeedback({
        type: 'error',
        message: 'CATBOX_USERHASH is mandatory when Catbox.moe cloud storage or mirror sync is enabled.',
      });
      return;
    }
    setSaving(true);
    try {
      const enteredHash = catboxUserhash.trim() || undefined;
      const updated = await api.updateStorageSettings({
        database_mode: databaseMode,
        supabase_db_url: supabaseUrl.trim() || undefined,
        media_storage_mode: mediaStorageMode,
        catbox_userhash: enteredHash,
        admin_key: adminKey.trim() || undefined,
      });
      setStatus(updated);
      setSupabaseUrl('');
      setCatboxUserhash('');
      let syncNote = '';
      if (updated.media_storage_mode === 'local_catbox' && !updated.on_render) {
        const syncRes = await api.syncLocalMediaToCatbox({
          catbox_userhash: enteredHash,
          admin_key: adminKey.trim() || undefined,
        });
        syncNote =
          syncRes.uploaded_files > 0
            ? ` Replicated ${syncRes.uploaded_files} existing local file(s) to Catbox (${syncRes.updated_references} DB link(s) updated).`
            : ` All ${syncRes.already_remote} remote asset(s) already synced.`;
      }
      setFeedback({
        type: 'success',
        message: `Saved! Active DB: ${updated.database_mode} (${updated.dialect}) · Media: ${updated.media_storage_mode}.${syncNote}`,
      });
      onRefresh();
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Failed to save settings.',
      });
    } finally {
      setSaving(false);
    }
  };

  const handleMigrate = async () => {
    setFeedback(null);
    setMigrateResult(null);
    if (!hasSavedOrEnteredSupabase) {
      setFeedback({ type: 'error', message: 'Enter target Supabase PostgreSQL URL before migrating.' });
      return;
    }
    if (uploadMediaOnMigrate && !hasSavedOrEnteredHash) {
      setFeedback({
        type: 'error',
        message: 'CATBOX_USERHASH is mandatory to upload local media files to Catbox.moe during migration.',
      });
      return;
    }
    setMigrating(true);
    try {
      const res = await api.migrateDatabase({
        target_url: supabaseUrl.trim() || undefined,
        upload_media_to_catbox: uploadMediaOnMigrate,
        catbox_userhash: catboxUserhash.trim() || undefined,
        switch_to_target: switchAfterMigrate,
        admin_key: adminKey.trim() || undefined,
      });
      setMigrateResult(res);
      if (res.active_status) {
        setStatus(res.active_status);
        setDatabaseMode(res.active_status.database_mode);
        setMediaStorageMode(res.active_status.media_storage_mode);
      }
      setSupabaseUrl('');
      setCatboxUserhash('');
      setFeedback({
        type: 'success',
        message: `Migrated ${res.counts.episodes} episode(s), ${res.counts.scenes} scene(s), and uploaded ${res.counts.uploaded_media} media file(s) to Catbox.`,
      });
      onRefresh();
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Database migration failed.',
      });
    } finally {
      setMigrating(false);
    }
  };

  const handleCleanupStorage = async () => {
    setCleaning(true);
    setFeedback(null);
    try {
      const res = await api.cleanupStorage({
        includeLocalSqliteRefs: true,
        clearTemp: true,
        adminKey: adminKey.trim() || undefined,
      });
      setFeedback({
        type: 'success',
        message: `Cleaned ${res.removed_media_files} orphan media file(s), ${res.removed_sfx_files} old/duplicate SFX file(s), and ${res.removed_temp_files} temp file(s) (${res.freed_mb} MB freed; retained ${res.retained_referenced_files} active/backup references).`,
      });
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Storage cleanup failed.',
      });
    } finally {
      setCleaning(false);
    }
  };

  const handleSyncCatbox = async () => {
    setSyncingCatbox(true);
    setFeedback(null);
    try {
      const res = await api.syncLocalMediaToCatbox({
        catbox_userhash: catboxUserhash.trim() || undefined,
        admin_key: adminKey.trim() || undefined,
      });
      setFeedback({
        type: 'success',
        message: `Synced Local → Catbox: uploaded ${res.uploaded_files} file(s), updated ${res.updated_references} DB link(s), ${res.already_remote} already mirrored (skipped ${res.skipped_missing} missing).`,
      });
      onRefresh();
    } catch (err: any) {
      setFeedback({
        type: 'error',
        message: err?.response?.data?.detail || err?.message || 'Catbox mirror sync failed.',
      });
    } finally {
      setSyncingCatbox(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md">
      <div className="bg-[#121826] border border-slate-800 rounded-2xl max-w-2xl w-full max-h-[92vh] flex flex-col overflow-hidden shadow-2xl">
        {/* Modal Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800 bg-slate-900/50">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center text-cyan-400">
              <Settings className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-white flex items-center gap-2">
                Storage & Database Settings
                {status?.on_render && (
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 font-semibold">
                    Render
                  </span>
                )}
              </h2>
              <p className="text-xs text-slate-400">
                Switch between Local SQLite & Supabase PostgreSQL, configure Catbox.moe cloud persistence, or migrate data.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Scrollable Body */}
        <div className="p-6 overflow-y-auto space-y-6">
          {/* Active Status Summary */}
          {status && (
            <div className="flex flex-wrap items-center gap-2 text-xs bg-slate-900/70 border border-slate-800 rounded-xl px-4 py-2.5">
              <span className="text-slate-400">Active DB:</span>
              <span className="font-semibold text-cyan-300">
                {status.database_mode === 'supabase' ? 'Supabase PostgreSQL' : 'Local SQLite'} ({status.dialect})
              </span>
              <span className="text-slate-600">·</span>
              <span className="text-slate-400">Media:</span>
              <span
                className={`font-semibold ${
                  status.media_storage_mode === 'catbox' || status.media_storage_mode === 'local_catbox'
                    ? status.catbox_ready
                      ? 'text-emerald-400'
                      : 'text-amber-400'
                    : 'text-slate-200'
                }`}
              >
                {status.media_storage_mode === 'local_catbox'
                  ? status.catbox_ready
                    ? 'Local + Catbox Mirror Sync'
                    : 'Local + Catbox (Userhash Required!)'
                  : status.media_storage_mode === 'catbox'
                    ? status.catbox_ready
                      ? 'Catbox.moe Cloud'
                      : 'Catbox.moe (Userhash Required!)'
                    : 'Local Disk'}
              </span>
              <button
                type="button"
                onClick={handleCleanupStorage}
                disabled={cleaning}
                title="Remove stale temp files, unreferenced dev media, and duplicate SFX files (keeps current + 1 previous per scene & 1 latest per SFX kind)"
                className="ml-auto px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-rose-500/15 border border-slate-700 hover:border-rose-500/35 text-[11px] font-medium text-slate-300 hover:text-rose-200 transition flex items-center gap-1.5 disabled:opacity-50"
              >
                <Trash2 className={`w-3.5 h-3.5 ${cleaning ? 'animate-pulse text-rose-300' : 'text-rose-400'}`} />
                <span>{cleaning ? 'Cleaning...' : 'Clean Cache & Dev Files'}</span>
              </button>
            </div>
          )}

          {/* Feedback Banner */}
          {feedback && (
            <div
              className={`rounded-xl px-4 py-3 text-xs flex items-start gap-2.5 border ${
                feedback.type === 'success'
                  ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                  : 'bg-rose-500/10 border-rose-500/30 text-rose-300'
              }`}
            >
              {feedback.type === 'success' ? (
                <CheckCircle className="w-4 h-4 shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
              )}
              <span className="leading-relaxed break-words">{feedback.message}</span>
            </div>
          )}

          {/* 1. Database Engine Selection */}
          <div className="space-y-3 bg-slate-900/40 border border-slate-800 rounded-xl p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Database className="w-4 h-4 text-cyan-400" />
                <h3 className="text-sm font-bold text-white">Database Backend</h3>
              </div>
              <button
                type="button"
                onClick={handleTestDb}
                disabled={testingDb}
                className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200 transition flex items-center gap-1.5 disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${testingDb ? 'animate-spin' : ''}`} />
                <span>Test Connection</span>
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2.5">
              <button
                type="button"
                onClick={() => setDatabaseMode('local')}
                className={`p-3 rounded-xl border text-left transition ${
                  databaseMode === 'local'
                    ? 'bg-cyan-500/15 border-cyan-500/50 text-white'
                    : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <HardDrive className="w-4 h-4 text-cyan-400" />
                  <span>Local SQLite</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-1 truncate">backend/storage/realistan.db</div>
              </button>

              <button
                type="button"
                onClick={() => setDatabaseMode('supabase')}
                className={`p-3 rounded-xl border text-left transition ${
                  databaseMode === 'supabase'
                    ? 'bg-cyan-500/15 border-cyan-500/50 text-white'
                    : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <Database className="w-4 h-4 text-emerald-400" />
                  <span>Supabase PostgreSQL</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-1 truncate">
                  {status?.has_supabase_url ? status.masked_supabase_url : 'Enter connection string'}
                </div>
              </button>
            </div>

            {databaseMode === 'supabase' && (
              <div className="space-y-1.5 pt-1">
                <label className="block text-xs font-medium text-slate-300">
                  Supabase PostgreSQL URL
                </label>
                <div className="relative">
                  <input
                    type={showSupabaseUrl ? 'text' : 'password'}
                    value={supabaseUrl}
                    onChange={(e) => setSupabaseUrl(e.target.value)}
                    placeholder={
                      status?.has_supabase_url
                        ? `Saved (${status.masked_supabase_url}) — paste new URL to replace`
                        : 'postgresql://postgres.[ref]:[password]@aws-0-...pooler.supabase.com:6543/postgres'
                    }
                    className="w-full bg-slate-950 border border-slate-700 focus:border-cyan-500 rounded-xl px-3.5 py-2 pr-10 text-xs text-slate-100 placeholder-slate-500 outline-none"
                  />
                  <button
                    type="button"
                    onClick={() => setShowSupabaseUrl((v) => !v)}
                    className="absolute right-2.5 top-2 text-slate-400 hover:text-white"
                  >
                    {showSupabaseUrl ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                  </button>
                </div>
                <p className="text-[11px] text-slate-500">
                  Supports Supabase Session (:5432) and Transaction Pooler (:6543) URLs with automatic SSL.
                </p>
              </div>
            )}
          </div>

          {/* 2. Catbox.moe Media Persistence */}
          <div className="space-y-3 bg-slate-900/40 border border-slate-800 rounded-xl p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cloud className="w-4 h-4 text-indigo-400" />
                <h3 className="text-sm font-bold text-white">Media Storage (Images, Audio, Video)</h3>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleSyncCatbox}
                  disabled={syncingCatbox}
                  title="Upload all un-mirrored local active & 1+1 backup files to Catbox.moe while keeping local copies intact"
                  className="px-3 py-1 rounded-lg bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/35 text-xs font-medium text-indigo-300 transition flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Cloud className={`w-3.5 h-3.5 ${syncingCatbox ? 'animate-pulse' : ''}`} />
                  <span>{syncingCatbox ? 'Syncing...' : 'Sync Local → Catbox'}</span>
                </button>
                <button
                  type="button"
                  onClick={handleTestCatbox}
                  disabled={testingCatbox}
                  className="px-3 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs font-medium text-slate-200 transition flex items-center gap-1.5 disabled:opacity-50"
                >
                  <RefreshCw className={`w-3.5 h-3.5 ${testingCatbox ? 'animate-spin' : ''}`} />
                  <span>Test Catbox</span>
                </button>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5">
              <button
                type="button"
                onClick={() => setMediaStorageMode('local')}
                className={`p-3 rounded-xl border text-left transition ${
                  mediaStorageMode === 'local'
                    ? 'bg-indigo-500/15 border-indigo-500/50 text-white'
                    : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <HardDrive className="w-4 h-4 text-slate-300" />
                  <span>Local Only</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-1">Only local disk (no cloud sync)</div>
              </button>

              <button
                type="button"
                onClick={() => setMediaStorageMode('local_catbox')}
                className={`p-3 rounded-xl border text-left transition ${
                  mediaStorageMode === 'local_catbox'
                    ? 'bg-emerald-500/15 border-emerald-500/50 text-white'
                    : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <ArrowLeftRight className="w-4 h-4 text-emerald-400" />
                  <span>Local + Catbox Mirror</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-1">Keep 1+1 locally & sync to Render</div>
              </button>

              <button
                type="button"
                onClick={() => setMediaStorageMode('catbox')}
                className={`p-3 rounded-xl border text-left transition ${
                  mediaStorageMode === 'catbox'
                    ? 'bg-indigo-500/15 border-indigo-500/50 text-white'
                    : 'bg-slate-900/70 border-slate-800 text-slate-400 hover:text-slate-200'
                }`}
              >
                <div className="flex items-center gap-2 font-semibold text-xs">
                  <Cloud className="w-4 h-4 text-indigo-400" />
                  <span>Catbox Cloud Only</span>
                </div>
                <div className="text-[11px] text-slate-400 mt-1">Render-only (deletes staging)</div>
              </button>
            </div>

            <div className="space-y-1.5 pt-1">
              <div className="flex items-center justify-between">
                <label className="block text-xs font-medium text-slate-300">
                  Catbox Userhash {(mediaStorageMode === 'catbox' || mediaStorageMode === 'local_catbox') && <span className="text-amber-400">(Mandatory)</span>}
                </label>
                {status?.has_catbox_userhash && (
                  <span className="text-[11px] text-emerald-400 font-mono">
                    Saved: {status.masked_catbox_userhash}
                  </span>
                )}
              </div>
              <div className="relative">
                <input
                  type={showUserhash ? 'text' : 'password'}
                  value={catboxUserhash}
                  onChange={(e) => setCatboxUserhash(e.target.value)}
                  placeholder={
                    status?.has_catbox_userhash
                      ? `Saved (${status.masked_catbox_userhash}) — enter new userhash to replace`
                      : 'Required Catbox account userhash (Profile -> Userhash)'
                  }
                  className="w-full bg-slate-950 border border-slate-700 focus:border-indigo-500 rounded-xl px-3.5 py-2 pr-10 text-xs text-slate-100 placeholder-slate-500 outline-none font-mono"
                />
                <button
                  type="button"
                  onClick={() => setShowUserhash((v) => !v)}
                  className="absolute right-2.5 top-2 text-slate-400 hover:text-white"
                >
                  {showUserhash ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
              <p className="text-[11px] text-slate-400 leading-relaxed">
                Uploads require your Catbox <code className="text-slate-200">userhash</code> (anonymous uploads are disabled) so deleting episodes/scenes/characters or regenerating bubbles also deletes files on Catbox.moe.
              </p>
            </div>
          </div>

          {/* 3. One-Click Local -> Supabase + Catbox Migration */}
          <div className="space-y-3 bg-slate-900/40 border border-slate-800 rounded-xl p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <ArrowLeftRight className="w-4 h-4 text-emerald-400" />
                <h3 className="text-sm font-bold text-white">Migrate Local Data → Supabase</h3>
              </div>
              <button
                type="button"
                onClick={handleMigrate}
                disabled={migrating}
                className="px-3.5 py-1.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/40 text-emerald-300 text-xs font-semibold transition flex items-center gap-1.5 disabled:opacity-50"
              >
                <ArrowLeftRight className={`w-3.5 h-3.5 ${migrating ? 'animate-spin' : ''}`} />
                <span>{migrating ? 'Migrating...' : 'Migrate Now'}</span>
              </button>
            </div>

            <div className="space-y-2 text-xs text-slate-300">
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={uploadMediaOnMigrate}
                  onChange={(e) => setUploadMediaOnMigrate(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                />
                <span>Upload existing local media files to Catbox.moe and rewrite URLs (uses Userhash)</span>
              </label>
              <label className="flex items-center gap-2 cursor-pointer">
                <input
                  type="checkbox"
                  checked={switchAfterMigrate}
                  onChange={(e) => setSwitchAfterMigrate(e.target.checked)}
                  className="rounded border-slate-700 bg-slate-950 text-cyan-500"
                />
                <span>Switch active database to Supabase right after migration completes</span>
              </label>
            </div>

            {migrateResult && (
              <div className="text-[11px] bg-slate-950/80 border border-slate-800 rounded-lg p-3 grid grid-cols-3 gap-2 text-slate-300">
                <div>Episodes: <strong className="text-white">{migrateResult.counts.episodes}</strong></div>
                <div>Global Cast: <strong className="text-white">{migrateResult.counts.global_characters ?? 0}</strong></div>
                <div>Characters: <strong className="text-white">{migrateResult.counts.characters}</strong></div>
                <div>Scenes: <strong className="text-white">{migrateResult.counts.scenes}</strong></div>
                <div>Modules: <strong className="text-white">{migrateResult.counts.provider_modules}</strong></div>
                <div>SFX Cache: <strong className="text-white">{migrateResult.counts.sfx_cache}</strong></div>
                <div>Catbox Uploads: <strong className="text-emerald-400">{migrateResult.counts.uploaded_media}</strong></div>
              </div>
            )}
          </div>

          {/* Optional Admin Key */}
          {status?.requires_admin_key && (
            <div className="space-y-1.5 bg-slate-900/40 border border-amber-500/30 rounded-xl p-4">
              <label className="flex items-center gap-1.5 text-xs font-medium text-amber-300">
                <Lock className="w-3.5 h-3.5" />
                <span>Settings Admin Key Required</span>
              </label>
              <input
                type="password"
                value={adminKey}
                onChange={(e) => setAdminKey(e.target.value)}
                placeholder="Enter SETTINGS_ADMIN_KEY"
                className="w-full bg-slate-950 border border-slate-700 focus:border-amber-500 rounded-xl px-3.5 py-2 text-xs text-slate-100 placeholder-slate-500 outline-none"
              />
            </div>
          )}
        </div>

        {/* Modal Footer */}
        <div className="px-6 py-4 border-t border-slate-800 bg-slate-900/60 flex items-center justify-between">
          <span className="text-[11px] text-slate-500">
            {status?.on_render
              ? 'Mirror permanent secrets in Render Dashboard -> Environment Variables.'
              : 'Changes apply immediately without restarting the server.'}
          </span>
          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-300 transition"
            >
              Close
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={saving}
              className="px-5 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-xs font-bold text-white shadow-lg shadow-cyan-500/20 transition disabled:opacity-50"
            >
              {saving ? 'Applying...' : 'Save & Apply'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
