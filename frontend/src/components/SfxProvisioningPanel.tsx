import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  CheckCircle2,
  Clock,
  Layers,
  PauseCircle,
  Play,
  Plus,
  RefreshCw,
  ShieldCheck,
  Trash2,
  Volume2,
} from 'lucide-react';
import { Character, Scene, SfxPlacementMode, SfxTimingConfig } from '../types';
import { api } from '../api/client';
import {
  computeSfxTimelinePreview,
  formatSfxPlacementBadge,
  getNormalizedSfxTiming,
  resolveSceneTurns,
} from '../utils/sfxTimeline';

interface SfxProvisioningPanelProps {
  scene: Scene;
  characters: Character[];
  isGenerating: boolean;
  onGenerateSfx: (sceneId: string, prompt: string, duration: number, forceRegenerate?: boolean) => Promise<void>;
  onUpdateScene: (sceneId: string, patch: Partial<Scene>) => Promise<void>;
  onToggleApproval: (sceneId: string, currentVal?: boolean) => void;
}

const SFX_QUICK_PRESETS = [
  'Sharp door latch click',
  'Heavy rain and distant thunder',
  'Porcelain teacup clinking on saucer',
  'Wooden door creaking open',
  'Phone buzzing sharply on table',
];

export const SfxProvisioningPanel: React.FC<SfxProvisioningPanelProps> = ({
  scene,
  characters,
  isGenerating,
  onGenerateSfx,
  onUpdateScene,
  onToggleApproval,
}) => {
  const [promptDraft, setPromptDraft] = useState(scene.sfx_prompt || '');
  const [durationDraft, setDurationDraft] = useState<number>(scene.sfx_duration || 3.0);
  const [timing, setTiming] = useState<Required<SfxTimingConfig>>(() =>
    getNormalizedSfxTiming(scene.sfx_timing)
  );
  const [showComposer, setShowComposer] = useState<boolean>(Boolean(scene.sfx_prompt));
  const [savingConfig, setSavingConfig] = useState(false);
  const [mixLoading, setMixLoading] = useState(false);
  const [mixError, setMixError] = useState<string | null>(null);
  const [mixAudioUrl, setMixAudioUrl] = useState<string | null>(null);
  const mixUrlRef = useRef<string | null>(null);

  useEffect(() => {
    setPromptDraft(scene.sfx_prompt || '');
    setDurationDraft(scene.sfx_duration && scene.sfx_duration > 0 ? scene.sfx_duration : 3.0);
    setShowComposer(Boolean(scene.sfx_prompt));
  }, [scene.id, scene.sfx_prompt, scene.sfx_duration]);

  useEffect(() => {
    setTiming(getNormalizedSfxTiming(scene.sfx_timing));
  }, [scene.id, scene.sfx_timing]);

  useEffect(() => {
    return () => {
      if (mixUrlRef.current) {
        URL.revokeObjectURL(mixUrlRef.current);
      }
    };
  }, []);

  const turns = useMemo(() => resolveSceneTurns(scene, characters), [scene, characters]);
  const hasMultipleTurns = turns.length >= 2;
  const maxTurnSplitIdx = Math.max(0, turns.length - 2);
  const maxCustomOffset = useMemo(() => {
    const baseDur = Number(scene.audio_duration || (turns.length > 0 ? turns[turns.length - 1].end_sec : 8));
    return Math.max(2, Number((baseDur + 1.5).toFixed(1)));
  }, [scene.audio_duration, turns]);

  const timeline = useMemo(
    () =>
      computeSfxTimelinePreview(
        {
          ...scene,
          sfx_prompt: promptDraft || scene.sfx_prompt,
          sfx_duration: durationDraft,
        },
        characters,
        timing
      ),
    [scene, characters, promptDraft, durationDraft, timing]
  );

  const placementBadge = useMemo(
    () => formatSfxPlacementBadge({ ...scene, sfx_timing: timing }, characters),
    [scene, timing, characters]
  );

  const clearMixPreview = () => {
    if (mixUrlRef.current) {
      URL.revokeObjectURL(mixUrlRef.current);
      mixUrlRef.current = null;
    }
    setMixAudioUrl(null);
    setMixError(null);
  };

  const persistTiming = async (next: Required<SfxTimingConfig>) => {
    setTiming(next);
    clearMixPreview();
    try {
      setSavingConfig(true);
      await onUpdateScene(scene.id, { sfx_timing: next });
    } catch (err) {
      console.error('Failed to save SFX placement:', err);
    } finally {
      setSavingConfig(false);
    }
  };

  const handleModeChange = (mode: SfxPlacementMode) => {
    if (mode === 'between') {
      const clampedIdx = Math.max(0, Math.min(maxTurnSplitIdx, timing.after_turn_index));
      void persistTiming({
        ...timing,
        mode: 'between',
        after_turn_index: clampedIdx,
        insert_pause: true,
        gap_sec: scene.sfx_timing?.mode === 'between' ? timing.gap_sec : 1.0,
      });
    } else if (mode === 'at_time') {
      const fallbackOffset =
        timing.offset_sec > 0
          ? timing.offset_sec
          : Number((turns.length >= 2 ? turns[1].start_sec : timeline.vocalDur * 0.5).toFixed(1));
      void persistTiming({
        ...timing,
        mode: 'at_time',
        offset_sec: Math.min(maxCustomOffset, Math.max(0, fallbackOffset)),
        insert_pause: scene.sfx_timing?.mode === 'at_time' ? timing.insert_pause : false,
      });
    } else {
      void persistTiming({
        ...timing,
        mode,
        insert_pause: true,
        gap_sec: timing.gap_sec ?? 1.5,
      });
    }
  };

  const handleSavePromptMetadata = async () => {
    const cleaned = promptDraft.trim();
    const clampedDur = Math.max(0.5, Math.min(15.0, Number(durationDraft) || 3.0));
    if (cleaned === (scene.sfx_prompt || '') && clampedDur === (scene.sfx_duration || 3.0)) {
      return;
    }
    try {
      setSavingConfig(true);
      await onUpdateScene(scene.id, {
        sfx_prompt: cleaned || undefined,
        sfx_duration: clampedDur,
      });
    } finally {
      setSavingConfig(false);
    }
  };

  const handleRemoveSfx = async () => {
    clearMixPreview();
    setPromptDraft('');
    setShowComposer(false);
    try {
      setSavingConfig(true);
      await onUpdateScene(scene.id, {
        sfx_prompt: '' as any,
        sfx_duration: 0.0,
        sfx_timing: null,
        sfx_approved: false,
      });
    } finally {
      setSavingConfig(false);
    }
  };

  const handlePreviewMix = async () => {
    try {
      setMixLoading(true);
      setMixError(null);
      const blob = await api.previewSceneAudioMix(scene.id, timing);
      if (mixUrlRef.current) {
        URL.revokeObjectURL(mixUrlRef.current);
      }
      const url = URL.createObjectURL(blob);
      mixUrlRef.current = url;
      setMixAudioUrl(url);
    } catch (err: any) {
      setMixError(err.response?.data?.detail || err.message || 'Failed to render mix preview');
    } finally {
      setMixLoading(false);
    }
  };

  const isProvisioned = Boolean(scene.sfx_prompt || showComposer);
  const needsGapControl =
    timing.mode === 'before' || timing.mode === 'after' || timing.insert_pause;
  const totalSafe = Math.max(0.5, timeline.totalSec);

  return (
    <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 space-y-3">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 flex-wrap">
        <div className="flex items-center gap-2 flex-wrap">
          <Volume2 className="w-4 h-4 text-amber-400" />
          <span className="text-xs font-bold text-white">
            Sound Effect Provisioning (Stable Audio 3)
          </span>
          {scene.sfx_audio_url && (
            <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 flex items-center gap-1">
              <ShieldCheck className="w-3 h-3" /> 0-Token Cache
            </span>
          )}
          {isProvisioned && (
            <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-500/10 text-amber-300 border border-amber-500/25">
              {placementBadge}
            </span>
          )}
          {savingConfig && (
            <span className="text-[10px] text-cyan-400 flex items-center gap-1">
              <RefreshCw className="w-2.5 h-2.5 animate-spin" /> Saving...
            </span>
          )}
        </div>

        <button
          type="button"
          onClick={() => onToggleApproval(scene.id, scene.sfx_approved)}
          className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[10px] font-semibold transition cursor-pointer ${
            scene.sfx_approved
              ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
              : 'bg-slate-800 text-slate-300 hover:text-white hover:bg-slate-700 border border-slate-700'
          }`}
        >
          <CheckCircle2
            className={`w-3 h-3 ${scene.sfx_approved ? 'text-emerald-400' : 'text-slate-400'}`}
          />
          <span>{scene.sfx_approved ? 'Approved' : 'Approve'}</span>
        </button>
      </div>

      {!isProvisioned ? (
        <div className="space-y-2.5 p-3 rounded-lg bg-slate-950/40 border border-slate-800/80">
          <div className="flex items-center justify-between gap-2 flex-wrap">
            <span className="text-xs text-slate-400 italic">
              No SFX attached yet — provision one here for beginning, between turns, or anywhere in timeline.
            </span>
            <button
              type="button"
              onClick={() => {
                setShowComposer(true);
                setPromptDraft('sharp door latch click');
                setDurationDraft(2.5);
              }}
              className="flex items-center gap-1 px-2.5 py-1 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs font-semibold transition"
            >
              <Plus className="w-3.5 h-3.5" />
              <span>Add Sound Effect</span>
            </button>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {SFX_QUICK_PRESETS.map(preset => (
              <button
                key={preset}
                type="button"
                onClick={() => {
                  setShowComposer(true);
                  setPromptDraft(preset);
                  setDurationDraft(2.5);
                }}
                className="text-[10px] px-2 py-0.5 rounded-md bg-slate-900 hover:bg-slate-800 text-slate-300 border border-slate-800 transition"
              >
                + {preset}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <>
          {/* Editable SFX Prompt + Duration + Render / Clear */}
          <div className="flex flex-wrap items-center gap-2 bg-slate-950/40 p-2.5 rounded-lg border border-slate-800/80">
            <input
              type="text"
              value={promptDraft}
              onChange={e => setPromptDraft(e.target.value)}
              onBlur={handleSavePromptMetadata}
              placeholder="Describe physical SFX (e.g. heavy iron gate creaking open)"
              className="flex-1 min-w-[180px] px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-slate-100 placeholder:text-slate-500 focus:outline-none focus:border-amber-400"
            />
            <div className="flex items-center gap-1 bg-slate-900 border border-slate-700 rounded-lg px-2 py-1">
              <Clock className="w-3 h-3 text-amber-400" />
              <input
                type="number"
                min={0.5}
                max={15}
                step={0.5}
                value={durationDraft}
                onChange={e => setDurationDraft(parseFloat(e.target.value) || 1.0)}
                onBlur={handleSavePromptMetadata}
                className="w-12 bg-transparent text-xs font-mono text-amber-300 font-semibold focus:outline-none"
                title="Target SFX duration (seconds)"
              />
              <span className="text-[10px] text-slate-400">s</span>
            </div>

            <button
              type="button"
              onClick={() => {
                if (!promptDraft.trim()) return;
                clearMixPreview();
                const normDraft = promptDraft.trim().toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ');
                const normSaved = (scene.sfx_prompt || '').trim().toLowerCase().replace(/[^a-z0-9\s]/g, ' ').replace(/\s+/g, ' ');
                const isExplicitRegenSameKind = Boolean(scene.sfx_audio_url && normSaved && normDraft === normSaved);
                void onGenerateSfx(
                  scene.id,
                  promptDraft.trim(),
                  Math.max(0.5, Math.min(15.0, Number(durationDraft) || 3.0)),
                  isExplicitRegenSameKind
                );
              }}
              disabled={isGenerating || !promptDraft.trim()}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs font-semibold transition disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isGenerating ? 'animate-spin' : ''}`} />
              <span>{scene.sfx_audio_url ? 'Regen SFX' : 'Render SFX'}</span>
            </button>

            <button
              type="button"
              onClick={handleRemoveSfx}
              title="Remove SFX from this scene"
              className="p-1.5 rounded-lg bg-slate-900 hover:bg-rose-500/15 text-slate-400 hover:text-rose-300 border border-slate-800 transition"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          </div>

          {/* Raw SFX audio */}
          {scene.sfx_audio_url ? (
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0">
                Raw SFX:
              </span>
              <audio
                controls
                src={api.getMediaUrl(scene.sfx_audio_url)}
                className="flex-1 h-8 rounded-lg"
              />
            </div>
          ) : (
            <div className="text-xs text-slate-500 italic">
              Click "Render SFX" to synthesize the sound effect audio.
            </div>
          )}

          {/* Placement & Timeline Provisioning */}
          <div className="rounded-xl bg-slate-950/60 border border-slate-800/90 p-3 space-y-3">
            <div className="flex items-center justify-between gap-2 flex-wrap">
              <span className="text-[11px] font-bold text-slate-200 flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-amber-400" />
                SFX Timeline Placement
              </span>

              {/* 4 Placement Mode Tabs */}
              <div className="flex items-center bg-slate-900 p-0.5 rounded-lg border border-slate-800 flex-wrap">
                <button
                  type="button"
                  onClick={() => handleModeChange('before')}
                  className={`px-2 py-1 rounded-md text-[11px] font-semibold transition ${
                    timing.mode === 'before'
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Before
                </button>
                <button
                  type="button"
                  onClick={() => handleModeChange('between')}
                  disabled={!hasMultipleTurns}
                  title={
                    hasMultipleTurns
                      ? 'Place SFX directly in between conversation turns'
                      : 'Add at least 2 dialogue turns to place SFX between turns (use Custom Time to insert anywhere)'
                  }
                  className={`px-2 py-1 rounded-md text-[11px] font-semibold transition disabled:opacity-40 ${
                    timing.mode === 'between'
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Between Turns
                </button>
                <button
                  type="button"
                  onClick={() => handleModeChange('at_time')}
                  className={`px-2 py-1 rounded-md text-[11px] font-semibold transition ${
                    timing.mode === 'at_time'
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  Custom Time
                </button>
                <button
                  type="button"
                  onClick={() => handleModeChange('after')}
                  className={`px-2 py-1 rounded-md text-[11px] font-semibold transition ${
                    timing.mode === 'after'
                      ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  After
                </button>
              </div>
            </div>

            {/* Between-Turns Selector */}
            {timing.mode === 'between' && hasMultipleTurns && (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-[11px] text-slate-400 shrink-0">Place after:</span>
                  <select
                    value={Math.min(maxTurnSplitIdx, timing.after_turn_index)}
                    onChange={e =>
                      void persistTiming({
                        ...timing,
                        mode: 'between',
                        after_turn_index: parseInt(e.target.value, 10) || 0,
                      })
                    }
                    className="flex-1 min-w-[200px] px-2.5 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-xs text-slate-200 focus:outline-none focus:border-amber-400"
                  >
                    {turns.slice(0, -1).map((t, idx) => {
                      const nextT = turns[idx + 1];
                      const snippet =
                        t.cleanText.length > 34 ? `${t.cleanText.slice(0, 34)}...` : t.cleanText;
                      return (
                        <option key={idx} value={idx} className="bg-slate-900 text-white">
                          Turn {idx + 1} ({t.speakerName}: "{snippet}") → before Turn {idx + 2} ({nextT.speakerName})
                        </option>
                      );
                    })}
                  </select>
                </div>

                <label className="inline-flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={timing.insert_pause}
                    onChange={e =>
                      void persistTiming({
                        ...timing,
                        insert_pause: e.target.checked,
                      })
                    }
                    className="rounded border-slate-700 bg-slate-900 text-amber-500 focus:ring-0"
                  />
                  <PauseCircle className="w-3.5 h-3.5 text-amber-400" />
                  <span>
                    Pause conversation around SFX (delays Turn {Math.min(maxTurnSplitIdx, timing.after_turn_index) + 2}+ & bubbles cleanly)
                  </span>
                </label>
              </div>
            )}

            {/* Custom Timestamp Controls */}
            {timing.mode === 'at_time' && (
              <div className="space-y-2">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="text-[11px] text-slate-400 shrink-0">Start at:</span>
                  <input
                    type="range"
                    min={0}
                    max={maxCustomOffset}
                    step={0.1}
                    value={Math.min(maxCustomOffset, timing.offset_sec)}
                    onChange={e =>
                      setTiming(prev => ({
                        ...prev,
                        offset_sec: parseFloat(e.target.value) || 0,
                      }))
                    }
                    onMouseUp={() => void persistTiming(timing)}
                    onTouchEnd={() => void persistTiming(timing)}
                    className="flex-1 min-w-[140px] accent-amber-400"
                  />
                  <div className="flex items-center gap-1 bg-slate-900 border border-slate-700 rounded-lg px-2 py-1">
                    <input
                      type="number"
                      min={0}
                      max={60}
                      step={0.1}
                      value={Number(timing.offset_sec.toFixed(1))}
                      onChange={e =>
                        setTiming(prev => ({
                          ...prev,
                          offset_sec: Math.max(0, parseFloat(e.target.value) || 0),
                        }))
                      }
                      onBlur={() => void persistTiming(timing)}
                      className="w-14 bg-transparent text-xs font-mono text-amber-300 font-semibold focus:outline-none"
                    />
                    <span className="text-[10px] text-slate-400">s</span>
                  </div>
                </div>

                {turns.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-[10px] text-slate-500">Snap to turn:</span>
                    {turns.map((t, idx) => (
                      <button
                        key={idx}
                        type="button"
                        onClick={() =>
                          void persistTiming({
                            ...timing,
                            mode: 'at_time',
                            offset_sec: Number(t.start_sec.toFixed(1)),
                          })
                        }
                        className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-900 hover:bg-slate-800 border border-slate-700 text-slate-300 transition"
                      >
                        T{idx + 1} ({t.start_sec.toFixed(1)}s)
                      </button>
                    ))}
                  </div>
                )}

                <label className="inline-flex items-center gap-2 text-[11px] text-slate-300 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={timing.insert_pause}
                    onChange={e =>
                      void persistTiming({
                        ...timing,
                        insert_pause: e.target.checked,
                      })
                    }
                    className="rounded border-slate-700 bg-slate-900 text-amber-500 focus:ring-0"
                  />
                  <PauseCircle className="w-3.5 h-3.5 text-amber-400" />
                  <span>
                    Pause dialogue at {timing.offset_sec.toFixed(1)}s instead of layering SFX underneath voice
                  </span>
                </label>
              </div>
            )}

            {/* Gap + Volume Controls */}
            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <div className="flex items-center gap-2">
                {needsGapControl && (
                  <div className="flex items-center gap-1.5 text-[11px]">
                    <span className="text-slate-400">Gap:</span>
                    {[0.0, 0.5, 1.0, 1.5, 2.0].map(g => (
                      <button
                        key={g}
                        type="button"
                        onClick={() => void persistTiming({ ...timing, gap_sec: g })}
                        className={`px-1.5 py-0.5 rounded font-mono text-[10px] border transition ${
                          Math.abs(timing.gap_sec - g) < 0.05
                            ? 'bg-amber-500/20 border-amber-500/40 text-amber-300'
                            : 'bg-slate-900 border-slate-800 text-slate-400 hover:text-slate-200'
                        }`}
                      >
                        {g}s
                      </button>
                    ))}
                  </div>
                )}
              </div>

              <div className="flex items-center gap-2 text-[11px]">
                <span className="text-slate-400">SFX Vol:</span>
                <input
                  type="range"
                  min={0.2}
                  max={1.3}
                  step={0.05}
                  value={timing.volume}
                  onChange={e =>
                    setTiming(prev => ({ ...prev, volume: parseFloat(e.target.value) || 0.85 }))
                  }
                  onMouseUp={() => void persistTiming(timing)}
                  onTouchEnd={() => void persistTiming(timing)}
                  className="w-20 accent-amber-400"
                />
                <span className="text-[10px] font-mono text-amber-300 w-9 text-right">
                  {Math.round(timing.volume * 100)}%
                </span>
              </div>
            </div>

            {/* Dual-Track Proportional Visual Timeline */}
            <div className="space-y-1.5 pt-1">
              <div className="flex items-center justify-between text-[10px] font-mono text-slate-500">
                <span>0.0s</span>
                <span>Estimated Scene Audio ({timeline.totalSec.toFixed(1)}s)</span>
              </div>

              {/* Track 1: Vocal Dialogue Turns */}
              <div className="relative h-6 rounded-md bg-slate-900 border border-slate-800 overflow-hidden">
                {timeline.blocks
                  .filter(b => b.kind === 'turn')
                  .map((b, i) => {
                    const leftPct = (b.startSec / totalSafe) * 100;
                    const widthPct = Math.max(2, ((b.endSec - b.startSec) / totalSafe) * 100);
                    return (
                      <div
                        key={i}
                        style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
                        title={`${b.label}: ${b.startSec.toFixed(1)}s – ${b.endSec.toFixed(1)}s`}
                        className="absolute top-0.5 bottom-0.5 rounded bg-emerald-500/25 border border-emerald-500/50 px-1 flex items-center text-[9px] font-mono text-emerald-200 truncate"
                      >
                        {b.label}
                      </div>
                    );
                  })}
              </div>

              {/* Track 2: SFX Placement */}
              <div className="relative h-5 rounded-md bg-slate-900 border border-slate-800 overflow-hidden">
                {timeline.sfxEndSec > timeline.sfxStartSec && (
                  <div
                    style={{
                      left: `${(timeline.sfxStartSec / totalSafe) * 100}%`,
                      width: `${Math.max(3, ((timeline.sfxEndSec - timeline.sfxStartSec) / totalSafe) * 100)}%`,
                    }}
                    title={`SFX: ${timeline.sfxStartSec.toFixed(1)}s – ${timeline.sfxEndSec.toFixed(1)}s`}
                    className="absolute top-0.5 bottom-0.5 rounded bg-amber-500/35 border border-amber-400/70 px-1 flex items-center text-[9px] font-mono text-amber-200 truncate"
                  >
                    SFX ({timeline.sfxStartSec.toFixed(1)}s–{timeline.sfxEndSec.toFixed(1)}s)
                  </div>
                )}
              </div>
            </div>

            {/* Combined Voice + SFX Mix Audition */}
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <button
                type="button"
                onClick={handlePreviewMix}
                disabled={mixLoading || (!scene.audio_url && !scene.sfx_audio_url)}
                className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 text-xs font-semibold transition disabled:opacity-40"
              >
                {mixLoading ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Play className="w-3.5 h-3.5" />
                )}
                <span>{mixAudioUrl ? 'Refresh Mixed Preview' : 'Preview Voice + SFX Mix'}</span>
              </button>

              {mixAudioUrl && (
                <audio
                  controls
                  autoPlay
                  src={mixAudioUrl}
                  className="flex-1 min-w-[180px] h-8 rounded-lg"
                />
              )}
            </div>

            {mixError && (
              <div className="text-[11px] text-rose-300 bg-rose-500/10 border border-rose-500/30 rounded-lg px-2.5 py-1.5">
                {mixError}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
};
