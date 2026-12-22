import React, { useState, useEffect } from 'react';
import { Sparkles, Image as ImageIcon, Mic, CheckCircle2, RefreshCw, Upload, Film, ArrowRight, MessageSquare, ArrowLeftRight, Move, Gauge, Edit3, ChevronLeft, ChevronRight, Undo2 } from 'lucide-react';
import { Episode, Scene, Character } from '../types';
import { api } from '../api/client';
import { BubbleEditorModal } from './BubbleEditorModal';
import { ImagePromptEditModal } from './ImagePromptEditModal';
import { SfxProvisioningPanel } from './SfxProvisioningPanel';
import { repairMissingTagBrackets } from '../utils/dialogueTags';

function isNarratorDialogueLine(line: string): boolean {
  const trimmed = line.trim();
  return /^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]/i.test(trimmed) || /\[(?:narration|narrator|voiceover)\]/i.test(trimmed);
}

function stripLeadingVoicePrefix(body: string, label: string): string {
  if (!label) return body;
  const escaped = label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return body.replace(new RegExp(`^\\(${escaped}\\)\\s*:\\s*`, 'i'), '').trim();
}

function formatOpenRouterPreview(
  dialogue: string,
  characters: Character[],
  narratorVoice: string = 'Man Voice',
  narratorVoiceId: string = ''
): string {
  if (!dialogue) return '';
  return dialogue
    .split('\n')
    .map(l => l.trim())
    .filter(Boolean)
    .map(line => {
      const narrM = line.match(/^(?:NARRATOR|NARRATION|VOICEOVER)\s*[:\-]\s*(.*)$/i);
      if (narrM) {
        const body = repairMissingTagBrackets(narrM[1].trim());
        const voiceLabel = ((narratorVoice || '').trim() || 'Man Voice').toLowerCase();
        const pinnedNarrId = (narratorVoiceId || '').trim();
        if (pinnedNarrId) {
          const cleanBody = stripLeadingVoicePrefix(body, voiceLabel);
          return `[Voice ID: ${pinnedNarrId.slice(0, 8)}...] ${cleanBody}`;
        }
        return `(${voiceLabel}) : ${body}`;
      }
      const m = line.match(/^S(\d+):\s*(.*)$/);
      if (m) {
        const slot = parseInt(m[1], 10);
        const body = repairMissingTagBrackets(m[2].trim());
        const char = characters.find(c => c.speaker_slot === slot);
        const label = ((char?.gender && char.gender.trim()) || char?.name || `Speaker S${slot}`).toLowerCase();
        const pinnedVoiceId = (char?.voice_id || '').trim();
        if (pinnedVoiceId) {
          const cleanBody = stripLeadingVoicePrefix(body, label);
          return `[Voice ID: ${pinnedVoiceId.slice(0, 8)}...] ${cleanBody}`;
        }
        if (new RegExp(`^\\(${label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\\)\\s*:`, 'i').test(body)) {
          return body;
        }
        return `(${label}) : ${body}`;
      }
      return repairMissingTagBrackets(line);
    })
    .join('\n');
}

interface MediaStudioViewProps {
  episode: Episode;
  onProceedToClips: () => void;
  onRefresh: () => void;
}

export const MediaStudioView: React.FC<MediaStudioViewProps> = ({
  episode,
  onProceedToClips,
  onRefresh
}) => {
  const [scenes, setScenes] = useState<Scene[]>(episode.scenes || []);
  const [loadingScenes, setLoadingScenes] = useState<{ [id: string]: { img?: boolean; voice?: boolean; sfx?: boolean } }>({});
  const [bubbleLoading, setBubbleLoading] = useState<{ [id: string]: boolean }>({});
  const [selectedSceneForBubbleEdit, setSelectedSceneForBubbleEdit] = useState<Scene | null>(null);
  const [selectedSceneForPromptEdit, setSelectedSceneForPromptEdit] = useState<Scene | null>(null);
  const [batchLoading, setBatchLoading] = useState(false);
  const [voicePace, setVoicePace] = useState<{ [sceneId: string]: number }>({});
  const [paceAdjusting, setPaceAdjusting] = useState<{ [sceneId: string]: boolean }>({});
  const [previewTurnMap, setPreviewTurnMap] = useState<{ [sceneId: string]: number }>({});
  const [refreshKey, setRefreshKey] = useState<number>(Date.now());

  useEffect(() => {
    setScenes(episode.scenes || []);
  }, [episode.scenes]);

  const handleToggleBubbles = async (sceneId: string) => {
    try {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: true }));
      const curTurn = previewTurnMap[sceneId] ?? 0;
      const res = await api.toggleSceneBubbles(sceneId, { preview_turn: curTurn });
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc && res.image_url) {
        sc.image_url = res.image_url;
      }
      setRefreshKey(Date.now());
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleStepPreviewTurn = async (sceneId: string, nextTurn: number) => {
    try {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: true }));
      setPreviewTurnMap(prev => ({ ...prev, [sceneId]: nextTurn }));
      const res = await api.burnSceneBubbles(sceneId, { preview_turn: nextTurn });
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc && res.image_url) {
        sc.image_url = res.image_url;
      }
      setRefreshKey(Date.now());
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleQuickSwapBubbles = async (sceneId: string) => {
    try {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: true }));
      const curTurn = previewTurnMap[sceneId] ?? 0;
      const res = await api.burnSceneBubbles(sceneId, { swap: true, preview_turn: curTurn });
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc && res.image_url) {
        sc.image_url = res.image_url;
        sc.bubble_positions = res.bubble_positions;
      }
      setRefreshKey(Date.now());
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleSaveBubblePositions = async (
    sceneId: string,
    positions: Array<{ bubble_idx?: number; slot: number; speaker_slot?: number; x_pct: number; y_pct: number; w_pct?: number; h_pct?: number; tail_dir?: string; bubble_type?: 'speech' | 'thought'; font_size?: number }>,
    previewTurnIndex?: number
  ) => {
    try {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: true }));
      const pTurn = previewTurnIndex ?? previewTurnMap[sceneId] ?? 0;
      setPreviewTurnMap(prev => ({ ...prev, [sceneId]: pTurn }));
      const res = await api.burnSceneBubbles(sceneId, { positions, preview_turn: pTurn });
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc && res.image_url) {
        sc.image_url = res.image_url;
        sc.bubble_positions = res.bubble_positions;
      }
      setRefreshKey(Date.now());
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBubbleLoading(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleGenerateImage = async (sceneId: string) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: true } }));
      await api.generateSceneImage(sceneId);
      setRefreshKey(Date.now());
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: false } }));
    }
  };

  const handleRegenWithPrompt = async (sceneId: string, newPrompt: string) => {
    try {
      // 1. Optimistic update
      setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, image_prompt: newPrompt } : s));
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc) {
        sc.image_prompt = newPrompt;
      }
      // 2. Persist updated prompt to backend
      await api.updateScene(sceneId, { image_prompt: newPrompt });
      // 3. Close the modal
      setSelectedSceneForPromptEdit(null);
      // 4. Trigger regeneration at the same place
      await handleGenerateImage(sceneId);
    } catch (err) {
      console.error('Failed to update prompt and regenerate:', err);
      setSelectedSceneForPromptEdit(null);
    }
  };

  const handleSavePromptOnly = async (sceneId: string, newPrompt: string) => {
    try {
      setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, image_prompt: newPrompt } : s));
      const sc = episode.scenes.find(s => s.id === sceneId);
      if (sc) {
        sc.image_prompt = newPrompt;
      }
      await api.updateScene(sceneId, { image_prompt: newPrompt });
      setSelectedSceneForPromptEdit(null);
      onRefresh();
    } catch (err) {
      console.error('Failed to save prompt:', err);
    }
  };

  const handleUploadImage = async (sceneId: string, file: File) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: true } }));
      await api.uploadCustomSceneImage(sceneId, file);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: false } }));
    }
  };

  const handleGenerateVoice = async (sceneId: string) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], voice: true } }));
      const speed = voicePace[sceneId] || 1.0;
      await api.generateSceneVoice(sceneId, speed);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], voice: false } }));
    }
  };

  const handleAdjustSpeedOnly = async (sceneId: string, speed: number) => {
    try {
      setPaceAdjusting(prev => ({ ...prev, [sceneId]: true }));
      await api.adjustSceneVoiceSpeed(sceneId, speed);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setPaceAdjusting(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleRealignTimings = async (sceneId: string) => {
    try {
      setPaceAdjusting(prev => ({ ...prev, [sceneId]: true }));
      await api.realignSceneTimings(sceneId);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setPaceAdjusting(prev => ({ ...prev, [sceneId]: false }));
    }
  };

  const handleGenerateSfx = async (sceneId: string, prompt?: string, duration?: number, forceRegenerate?: boolean) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], sfx: true } }));
      await api.generateSceneSfx(
        sceneId,
        prompt !== undefined ? { prompt, duration, force_regenerate: Boolean(forceRegenerate) } : undefined
      );
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], sfx: false } }));
    }
  };

  const handleRestorePreviousImage = async (sceneId: string) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: true } }));
      await api.restorePreviousSceneImage(sceneId);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], img: false } }));
    }
  };

  const handleRestorePreviousVoice = async (sceneId: string) => {
    try {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], voice: true } }));
      await api.restorePreviousSceneVoice(sceneId);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setLoadingScenes(prev => ({ ...prev, [sceneId]: { ...prev[sceneId], voice: false } }));
    }
  };

  const handleUpdateSfxFields = async (sceneId: string, patch: Partial<Scene>) => {
    setScenes(prev => prev.map(s => (s.id === sceneId ? { ...s, ...patch } : s)));
    const sc = episode.scenes.find(s => s.id === sceneId);
    if (sc) {
      Object.assign(sc, patch);
    }
    try {
      await api.updateScene(sceneId, patch);
      onRefresh();
    } catch (err) {
      console.error('Failed to update scene SFX settings:', err);
      onRefresh();
    }
  };

  const handleToggleApproval = async (
    sceneId: string,
    field: 'image_approved' | 'audio_approved' | 'sfx_approved',
    currentVal?: boolean
  ) => {
    const nextVal = !Boolean(currentVal);
    // 1. Instant optimistic local UI update (0ms lag)
    setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, [field]: nextVal } : s));

    // 2. Also keep prop mutated in place
    const sc = episode.scenes.find(s => s.id === sceneId);
    if (sc) {
      sc[field] = nextVal;
    }

    try {
      await api.updateScene(sceneId, { [field]: nextVal });
    } catch (err) {
      console.error(`Failed to update ${field}:`, err);
      // Revert if error
      setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, [field]: currentVal } : s));
      if (sc) {
        sc[field] = Boolean(currentVal);
      }
    } finally {
      onRefresh();
    }
  };

  const handleBatchImages = async () => {
    try {
      setBatchLoading(true);
      await api.batchGenerateImages(episode.id);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBatchLoading(false);
    }
  };

  const handleBatchVoices = async () => {
    try {
      setBatchLoading(true);
      await api.batchGenerateVoices(episode.id);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBatchLoading(false);
    }
  };

  const handleApproveAllMedia = async () => {
    // Optimistic UI update
    setScenes(prev => prev.map(s => ({
      ...s,
      image_approved: true,
      audio_approved: true,
      sfx_approved: true
    })));
    try {
      await Promise.all(
        scenes.map(s => api.updateScene(s.id, {
          image_approved: true,
          audio_approved: true,
          sfx_approved: true
        }))
      );
      await api.updateEpisode(episode.id, { current_step: 'CLIPS_REVIEW' });
      onProceedToClips();
    } catch (err) {
      console.error('Failed to approve all media:', err);
    } finally {
      onRefresh();
    }
  };

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Action Toolbar */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Sparkles className="w-5 h-5 text-cyan-400" />
            <h2 className="text-base font-bold text-white">Checkpoint 3: Media Generation Studio</h2>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            Generate and approve 9:16 portrait images, OpenRouter Fish Audio S3 Pro dialogue vocals, and cached sound effects.
          </p>
        </div>

        <div className="flex items-center gap-2 flex-wrap">
          <button
            onClick={handleBatchImages}
            disabled={batchLoading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition"
          >
            <ImageIcon className="w-3.5 h-3.5 text-cyan-400" />
            <span>Gen Missing Images</span>
          </button>

          <button
            onClick={handleBatchVoices}
            disabled={batchLoading}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition"
          >
            <Mic className="w-3.5 h-3.5 text-emerald-400" />
            <span>Gen Missing Voices</span>
          </button>

          <button
            onClick={handleApproveAllMedia}
            className="flex items-center gap-2 px-5 py-2 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 transition"
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>Approve All & Assemble Clips</span>
            <ArrowRight className="w-4 h-4 ml-1" />
          </button>
        </div>
      </div>

      {/* Scene Media Cards */}
      <div className="space-y-6">
        {scenes.map((scene, idx) => {
          const loading = loadingScenes[scene.id] || {};
          const nonEmptyLines = (scene.dialogue || '').split('\n').map(l => l.trim()).filter(Boolean);
          const hasCharacterBubbleLines = nonEmptyLines.some(l => !isNarratorDialogueLine(l));
          const isNarrationOnly = nonEmptyLines.length > 0 && !hasCharacterBubbleLines;

          return (
            <div
              key={scene.id}
              className="bg-[#121826] border border-slate-800 rounded-2xl p-5 grid grid-cols-1 md:grid-cols-12 gap-6"
            >
              {/* Left Column: 9:16 Portrait Image Preview */}
              <div className="md:col-span-5 flex flex-col items-center">
                <div className="w-full flex items-center justify-between mb-2">
                  <div className="flex items-center gap-2">
                    <span className="w-6 h-6 rounded-lg bg-cyan-500/10 text-cyan-400 font-bold text-xs flex items-center justify-center font-mono">
                      {idx + 1}
                    </span>
                    <span className="text-xs font-bold text-white truncate max-w-[180px]">
                      {scene.scene_heading || `Scene ${idx + 1}`}
                    </span>
                  </div>

                  <button
                    type="button"
                    onClick={() => handleToggleApproval(scene.id, 'image_approved', scene.image_approved)}
                    className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold transition cursor-pointer ${
                      scene.image_approved
                        ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                        : 'bg-slate-800 text-slate-300 hover:text-white hover:bg-slate-700 border border-slate-700'
                    }`}
                  >
                    <CheckCircle2 className={`w-3.5 h-3.5 ${scene.image_approved ? 'text-emerald-400' : 'text-slate-400'}`} />
                    <span>{scene.image_approved ? 'Approved' : 'Approve'}</span>
                  </button>
                </div>

                {/* 9:16 Aspect Ratio Frame */}
                <div className="relative w-full max-w-[240px] aspect-[9/16] rounded-xl overflow-hidden bg-slate-900 border border-slate-800 flex items-center justify-center group shadow-xl">
                  {scene.image_url ? (
                    <>
                      <img
                        src={api.appendCacheBust(api.getMediaUrl(scene.image_url), refreshKey)}
                        alt={`Scene ${scene.scene_number}`}
                        className="w-full h-full object-cover"
                      />
                      {Boolean(
                        scene.image_url &&
                        (scene.image_url.includes('_bubbles') ||
                          (scene.raw_image_url && scene.image_url !== scene.raw_image_url))
                      ) && (
                        <div className="absolute top-2 left-2 bg-slate-900/85 border border-cyan-500/50 text-cyan-300 text-[10px] px-2 py-0.5 rounded-md font-semibold flex items-center gap-1 backdrop-blur-xs shadow-md">
                          <MessageSquare className="w-3 h-3 text-cyan-400" />
                          <span>Speech Bubbles On</span>
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="text-center p-4 space-y-2">
                      <ImageIcon className="w-8 h-8 text-slate-600 mx-auto" />
                      <div className="text-xs text-slate-400">9:16 Portrait Photo</div>
                      <div className="text-[10px] text-slate-500">Viggle Qwen Turbo</div>
                    </div>
                  )}

                  {loading.img && (
                    <div className="absolute inset-0 bg-black/60 backdrop-blur-xs flex items-center justify-center text-cyan-400">
                      <RefreshCw className="w-6 h-6 animate-spin" />
                    </div>
                  )}
                </div>

                {/* Image controls */}
                <div className="w-full max-w-[240px] flex items-center justify-between gap-2 mt-3">
                  {scene.image_url ? (
                    <button
                      onClick={() => setSelectedSceneForPromptEdit(scene)}
                      disabled={loading.img}
                      className="flex-1 flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-400 text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                      title="Open dialog to edit image prompt and regenerate"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                      <span>Edit & Regen</span>
                    </button>
                  ) : (
                    <div className="flex-1 flex items-center gap-1.5">
                      <button
                        onClick={() => handleGenerateImage(scene.id)}
                        disabled={loading.img}
                        className="flex-1 flex items-center justify-center gap-1.5 py-2 px-3 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-400 text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                      >
                        <RefreshCw className={`w-3.5 h-3.5 ${loading.img ? 'animate-spin' : ''}`} />
                        <span>Generate</span>
                      </button>
                      <button
                        type="button"
                        onClick={() => setSelectedSceneForPromptEdit(scene)}
                        disabled={loading.img}
                        title="Edit image prompt before generating"
                        className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 hover:text-white transition cursor-pointer"
                      >
                        <Edit3 className="w-3.5 h-3.5 text-slate-400 hover:text-cyan-400" />
                      </button>
                    </div>
                  )}

                  <label className="p-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 cursor-pointer transition" title="Upload custom image">
                    <Upload className="w-4 h-4" />
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={e => {
                        if (e.target.files?.[0]) handleUploadImage(scene.id, e.target.files[0]);
                      }}
                    />
                  </label>
                </div>

                {(scene.previous_image_url || scene.previous_raw_image_url) && (
                  <button
                    type="button"
                    onClick={() => handleRestorePreviousImage(scene.id)}
                    disabled={loading.img}
                    title="Swap back to the retained previous image backup"
                    className="w-full max-w-[240px] mt-1.5 flex items-center justify-center gap-1.5 py-1 px-2.5 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-700/80 text-slate-300 hover:text-cyan-300 text-[10px] font-medium transition disabled:opacity-50 cursor-pointer"
                  >
                    <Undo2 className="w-3 h-3 text-cyan-400" />
                    <span>Restore Previous Image</span>
                  </button>
                )}

                {/* Speech Bubble Controls (only shown when slide has character speech/thought dialogue) */}
                {scene.image_url && hasCharacterBubbleLines && (
                  <div className="w-full max-w-[240px] space-y-1.5 mt-2.5">
                    {/* 1-Click Swap and Drag Positioning */}
                    <div className="flex items-center gap-1.5">
                      <button
                        onClick={() => setSelectedSceneForBubbleEdit(scene)}
                        title="Edit bubble positions, arrow pointers, styles and font size"
                        className="flex-1 flex items-center justify-center gap-1 py-1.5 px-2 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 text-[11px] font-semibold transition cursor-pointer"
                      >
                        <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                        <span>Edit Bubble</span>
                      </button>

                      <button
                        onClick={() => handleQuickSwapBubbles(scene.id)}
                        disabled={bubbleLoading[scene.id]}
                        title="Quick swap sides between characters"
                        className="flex items-center justify-center gap-1 py-1.5 px-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 hover:text-white text-[11px] font-semibold transition disabled:opacity-50"
                      >
                        <ArrowLeftRight className="w-3.5 h-3.5 text-amber-400" />
                        <span>Swap</span>
                      </button>
                    </div>

                    {/* Toggle Burned Bubbles On/Off + Multi-Turn Preview Stepper */}
                    {(() => {
                      const hasBubblesOn = Boolean(
                        scene.image_url &&
                        (scene.image_url.includes('_bubbles') ||
                          (scene.raw_image_url && scene.image_url !== scene.raw_image_url))
                      );
                      const charTurns = nonEmptyLines.filter(l => !isNarratorDialogueLine(l));
                      const activePreviewIdx = Math.max(0, Math.min(Math.max(0, charTurns.length - 1), previewTurnMap[scene.id] ?? 0));

                      return (
                        <div className="space-y-1.5">
                          <button
                            onClick={() => handleToggleBubbles(scene.id)}
                            disabled={bubbleLoading[scene.id]}
                            className={`w-full flex items-center justify-center gap-1.5 py-1 px-3 rounded-lg border text-[10px] font-medium transition ${
                              hasBubblesOn
                                ? 'bg-slate-900 border-slate-750 text-slate-400 hover:text-slate-200'
                                : 'bg-slate-800/80 border-slate-700 text-slate-300 hover:text-white hover:bg-slate-700'
                            }`}
                          >
                            <MessageSquare className="w-3 h-3 text-cyan-400" />
                            <span>
                              {bubbleLoading[scene.id]
                                ? 'Updating...'
                                : hasBubblesOn
                                ? 'Hide Speech Bubbles'
                                : 'Show Speech Bubbles'}
                            </span>
                          </button>

                          {charTurns.length > 1 && (
                            <div className="flex items-center justify-between bg-slate-900/90 border border-slate-800 rounded-lg px-2 py-1 text-[10px]">
                              <button
                                type="button"
                                onClick={() => handleStepPreviewTurn(scene.id, Math.max(0, activePreviewIdx - 1))}
                                disabled={bubbleLoading[scene.id] || activePreviewIdx <= 0}
                                className="p-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-35 cursor-pointer"
                                title="Preview previous turn bubble"
                              >
                                <ChevronLeft className="w-3.5 h-3.5" />
                              </button>
                              <span className="text-cyan-300 font-semibold">
                                Turn {activePreviewIdx + 1} / {charTurns.length} Preview
                              </span>
                              <button
                                type="button"
                                onClick={() => handleStepPreviewTurn(scene.id, Math.min(charTurns.length - 1, activePreviewIdx + 1))}
                                disabled={bubbleLoading[scene.id] || activePreviewIdx >= charTurns.length - 1}
                                className="p-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 disabled:opacity-35 cursor-pointer"
                                title="Preview next turn bubble"
                              >
                                <ChevronRight className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          )}
                        </div>
                      );
                    })()}
                  </div>
                )}
              </div>

              {/* Right Column: Cloned Vocal Dialogue & Cached SFX */}
              <div className="md:col-span-7 flex flex-col justify-between space-y-4">
                {/* Dialogue Audio Card */}
                <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 space-y-3">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <Mic className="w-4 h-4 text-emerald-400" />
                      <span className="text-xs font-bold text-white">
                        Vocal Dialogue (OpenRouter Fish Audio S3 Pro)
                      </span>
                      <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-400">
                        Speaker: {scene.speaker}
                      </span>
                    </div>

                    <button
                      type="button"
                      onClick={() => handleToggleApproval(scene.id, 'audio_approved', scene.audio_approved)}
                      className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-semibold transition cursor-pointer ${
                        scene.audio_approved
                          ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                          : 'bg-slate-800 text-slate-300 hover:text-white hover:bg-slate-700 border border-slate-700'
                      }`}
                    >
                      <CheckCircle2 className={`w-3 h-3 ${scene.audio_approved ? 'text-emerald-400' : 'text-slate-400'}`} />
                      <span>{scene.audio_approved ? 'Approved' : 'Approve'}</span>
                    </button>
                  </div>

                  {scene.dialogue && scene.dialogue.trim() ? (
                    <>
                      <p className="text-xs text-slate-200 font-mono bg-slate-950/40 p-2.5 rounded-lg border border-slate-800/80 leading-relaxed whitespace-pre-line">
                        {scene.dialogue}
                      </p>
                      <div className="text-[10px] font-mono text-cyan-300/90 bg-cyan-950/20 border border-cyan-500/20 rounded-lg px-2.5 py-1.5 whitespace-pre-line">
                        <span className="text-slate-400 uppercase font-sans font-bold tracking-wider mr-1.5">
                          OpenRouter Input:
                        </span>
                        {formatOpenRouterPreview(scene.dialogue, episode.characters || [], episode.narrator_voice || 'Man Voice', episode.narrator_voice_id || '')}
                      </div>
                      {((scene.audio_turn_timings && scene.audio_turn_timings.length > 0) || Boolean(scene.audio_url)) && (
                        <div className="space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                                Extracted Bubble Sync Windows
                                {scene.audio_turn_timings && scene.audio_turn_timings.length > 0
                                  ? ` (${scene.audio_turn_timings.length} turns)`
                                  : ' (not extracted yet)'}
                              </span>
                              {scene.audio_turn_timings && scene.audio_turn_timings.length > 0 && (
                                <span
                                  className={`text-[9px] font-bold uppercase px-1.5 py-0.5 rounded border ${
                                    scene.audio_turn_timings.some((t) => t.timing_source === 'openrouter_words')
                                      ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                                      : 'bg-slate-800/80 text-slate-400 border-slate-700'
                                  }`}
                                  title={
                                    scene.audio_turn_timings.some((t) => t.timing_source === 'openrouter_words')
                                      ? 'Word-level timestamps returned directly by OpenRouter Fish Audio API'
                                      : 'Timestamps estimated locally via expression-aware acoustic alignment (Render Voice to fetch OpenRouter word timestamps)'
                                  }
                                >
                                  {scene.audio_turn_timings.some((t) => t.timing_source === 'openrouter_words')
                                    ? 'OpenRouter API Words'
                                    : 'Local Acoustic DP'}
                                </span>
                              )}
                            </div>
                            {scene.audio_url && (
                              <button
                                type="button"
                                onClick={() => handleRealignTimings(scene.id)}
                                disabled={Boolean(paceAdjusting[scene.id] || loading.voice)}
                                className="text-[10px] font-semibold px-2 py-0.5 rounded bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 transition disabled:opacity-40 cursor-pointer"
                                title="Extract or re-sync bubble timestamps locally using speech expressions ([giggle]/[laughs]) and speaker switches without spending TTS tokens"
                              >
                                {paceAdjusting[scene.id]
                                  ? 'Syncing...'
                                  : scene.audio_turn_timings && scene.audio_turn_timings.length > 0
                                    ? 'Re-sync Timings'
                                    : 'Extract Timings'}
                              </button>
                            )}
                          </div>
                          {scene.audio_turn_timings && scene.audio_turn_timings.length > 0 && (
                            <div className="flex flex-wrap gap-1.5">
                              {scene.audio_turn_timings.map((t, tIdx) => (
                                <span
                                  key={tIdx}
                                  className="text-[10px] font-mono px-2 py-0.5 rounded-md bg-slate-900/90 border border-slate-800 text-slate-300"
                                  title={`${t.raw_text || t.text}${t.word_timings?.length ? ` • ${t.word_timings.length} word timestamps` : ''}`}
                                >
                                  T{t.turn_index + 1} · {t.bubble_type} ({t.start_sec.toFixed(1)}s–{t.end_sec.toFixed(1)}s)
                                </span>
                              ))}
                            </div>
                          )}
                        </div>
                      )}
                      {isNarrationOnly && (
                        <div className="text-[11px] text-amber-300 bg-amber-950/20 border border-amber-500/25 rounded-lg px-2.5 py-1.5">
                          Opening Voiceover Scene: artwork remains free of bubbles and renders with synced bottom subtitles during clip assembly.
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="text-xs text-amber-300/90 bg-amber-950/20 border border-amber-500/20 rounded-lg p-2.5">
                      Visual Opening / Silent Scene (no spoken dialogue). You can generate a silent track or rely on Sound Effects below.
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-2.5">
                    {scene.audio_url ? (
                      <audio
                        controls
                        src={api.getMediaUrl(scene.audio_url)}
                        className="flex-1 min-w-[180px] h-8 rounded-lg"
                      />
                    ) : (
                      <div className="flex-1 text-xs text-slate-500 italic">No vocal audio rendered yet</div>
                    )}

                    {/* Vocal Delivery Pace Selector */}
                    <div className="flex items-center gap-1.5 bg-slate-950/70 border border-slate-800 rounded-xl px-2.5 py-1.5 text-xs flex-shrink-0">
                      <Gauge className="w-3.5 h-3.5 text-cyan-400" />
                      <span className="text-[11px] text-slate-400 font-medium">Pace:</span>
                      <select
                        value={voicePace[scene.id] || 1.0}
                        onChange={(e) => {
                          const newPace = parseFloat(e.target.value);
                          setVoicePace(prev => ({ ...prev, [scene.id]: newPace }));
                          if (scene.audio_url && newPace !== 1.0) {
                            handleAdjustSpeedOnly(scene.id, newPace);
                          }
                        }}
                        disabled={loading.voice || paceAdjusting[scene.id]}
                        className="bg-transparent text-xs font-semibold text-slate-200 focus:outline-none cursor-pointer"
                        title="Adjust delivery speed / tempo without cloud re-synthesis"
                      >
                        <option value={0.85} className="bg-slate-900 text-white">0.85x (Slow)</option>
                        <option value={0.95} className="bg-slate-900 text-white">0.95x (Deliberate)</option>
                        <option value={1.0} className="bg-slate-900 text-white">1.0x (Normal)</option>
                        <option value={1.10} className="bg-slate-900 text-white">1.10x (Brisk)</option>
                        <option value={1.20} className="bg-slate-900 text-white">1.20x (Fast)</option>
                        <option value={1.30} className="bg-slate-900 text-white">1.30x (Rapid)</option>
                      </select>
                      {paceAdjusting[scene.id] && (
                        <RefreshCw className="w-3 h-3 text-cyan-400 animate-spin" />
                      )}
                    </div>

                    <button
                      onClick={() => handleGenerateVoice(scene.id)}
                      disabled={loading.voice}
                      className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-400 text-xs font-semibold transition disabled:opacity-50 flex-shrink-0"
                    >
                      <RefreshCw className={`w-3.5 h-3.5 ${loading.voice ? 'animate-spin' : ''}`} />
                      <span>
                        {!scene.dialogue || !scene.dialogue.trim()
                          ? (scene.audio_url ? 'Regen Silent' : 'Silent Track')
                          : (scene.audio_url ? 'Regen' : 'Synthesize')}
                      </span>
                    </button>

                    {scene.previous_audio_url && (
                      <button
                        type="button"
                        onClick={() => handleRestorePreviousVoice(scene.id)}
                        disabled={loading.voice || paceAdjusting[scene.id]}
                        title="Swap back to the retained previous speech take"
                        className="flex items-center gap-1 px-2.5 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-300 hover:text-cyan-300 text-xs font-medium transition disabled:opacity-50 flex-shrink-0 cursor-pointer"
                      >
                        <Undo2 className="w-3.5 h-3.5 text-cyan-400" />
                        <span>Prev</span>
                      </button>
                    )}
                  </div>
                </div>

                {/* Sound Effect (SFX) Provisioning & Timeline Placement */}
                <SfxProvisioningPanel
                  scene={scene}
                  characters={episode.characters || []}
                  isGenerating={Boolean(loading.sfx)}
                  onGenerateSfx={handleGenerateSfx}
                  onUpdateScene={handleUpdateSfxFields}
                  onToggleApproval={(id, val) => handleToggleApproval(id, 'sfx_approved', val)}
                />

                {/* Prompt Review */}
                <div
                  onClick={() => setSelectedSceneForPromptEdit(scene)}
                  className="group flex items-start gap-1.5 text-[11px] text-slate-400 hover:text-slate-200 px-2.5 py-1.5 rounded-xl bg-slate-900/40 hover:bg-slate-850/70 border border-slate-800/80 hover:border-cyan-500/40 cursor-pointer transition"
                  title="Click to view & edit image prompt"
                >
                  <Edit3 className="w-3 h-3 text-slate-500 group-hover:text-cyan-400 shrink-0 mt-0.5 transition" />
                  <div className="line-clamp-2">
                    <span className="font-semibold text-slate-300">Prompt: </span>
                    {scene.image_prompt || <span className="italic text-slate-500">No prompt set (click to edit)</span>}
                  </div>
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Interactive Bubble Drag-and-Drop Modal */}
      {selectedSceneForBubbleEdit && (
        <BubbleEditorModal
          scene={selectedSceneForBubbleEdit}
          characters={episode.characters || []}
          isOpen={true}
          initialTurnIndex={previewTurnMap[selectedSceneForBubbleEdit.id] ?? 0}
          onClose={() => setSelectedSceneForBubbleEdit(null)}
          onSave={async (positions, previewTurnIdx) => {
            await handleSaveBubblePositions(selectedSceneForBubbleEdit.id, positions, previewTurnIdx);
          }}
        />
      )}

      {/* Interactive Image Prompt Edit & Regen Modal */}
      {selectedSceneForPromptEdit && (
        <ImagePromptEditModal
          scene={selectedSceneForPromptEdit}
          characters={episode.characters || []}
          isOpen={true}
          onClose={() => setSelectedSceneForPromptEdit(null)}
          onRegenerate={async (newPrompt) => {
            const sceneId = selectedSceneForPromptEdit.id;
            await handleRegenWithPrompt(sceneId, newPrompt);
          }}
          onSavePromptOnly={async (newPrompt) => {
            const sceneId = selectedSceneForPromptEdit.id;
            await handleSavePromptOnly(sceneId, newPrompt);
          }}
        />
      )}
    </div>
  );
};
