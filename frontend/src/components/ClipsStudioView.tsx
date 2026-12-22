import React, { useState, useEffect } from 'react';
import { Film, CheckCircle2, RefreshCw, ArrowRight, ZoomIn, ZoomOut, Camera, Video, MessageSquare, Sparkles, Volume2, Focus, Zap } from 'lucide-react';
import { Episode, Scene, VideoAccelStatus } from '../types';
import { api } from '../api/client';
import { formatSfxPlacementBadge } from '../utils/sfxTimeline';

interface ClipsStudioViewProps {
  episode: Episode;
  onProceedToMaster: () => void;
  onRefresh: () => void;
}

export const ClipsStudioView: React.FC<ClipsStudioViewProps> = ({
  episode,
  onProceedToMaster,
  onRefresh
}) => {
  const [scenes, setScenes] = useState<Scene[]>(episode.scenes || []);
  const [renderingSceneId, setRenderingSceneId] = useState<string | null>(null);
  const [batchRendering, setBatchRendering] = useState(false);
  const [isFinishing, setIsFinishing] = useState(false);
  const [motionStyle, setMotionStyle] = useState<'speaker_focus' | 'push_in' | 'pull_out' | 'static'>('speaker_focus');
  const [animateDialogue, setAnimateDialogue] = useState<boolean>(true);
  const [videoAccel, setVideoAccel] = useState<VideoAccelStatus | null>(null);

  useEffect(() => {
    setScenes(episode.scenes || []);
  }, [episode.scenes]);

  useEffect(() => {
    let cancelled = false;
    api.getVideoAccelStatus()
      .then((info) => {
        if (!cancelled) setVideoAccel(info);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, []);

  const handleRenderClip = async (sceneId: string) => {
    try {
      setRenderingSceneId(sceneId);
      const res = await api.renderSceneClip(sceneId, motionStyle, animateDialogue);
      setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, clip_url: res.clip_url, clip_approved: true } : s));
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setRenderingSceneId(null);
    }
  };

  const handleBatchRender = async () => {
    try {
      setBatchRendering(true);
      await api.batchRenderClips(episode.id, motionStyle, animateDialogue);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setBatchRendering(false);
    }
  };

  const handleToggleApprove = async (sceneId: string, currentVal?: boolean) => {
    const nextVal = !Boolean(currentVal);
    // Instant optimistic update
    setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, clip_approved: nextVal } : s));
    const sc = episode.scenes.find(s => s.id === sceneId);
    if (sc) {
      sc.clip_approved = nextVal;
    }
    try {
      await api.updateScene(sceneId, { clip_approved: nextVal });
    } catch (err) {
      console.error('Failed to update clip approval:', err);
      setScenes(prev => prev.map(s => s.id === sceneId ? { ...s, clip_approved: currentVal } : s));
      if (sc) {
        sc.clip_approved = Boolean(currentVal);
      }
    } finally {
      onRefresh();
    }
  };

  const handleBuildMasterEpisode = async () => {
    try {
      setIsFinishing(true);
      await api.renderFinalEpisode(episode.id);
      onRefresh();
      onProceedToMaster();
    } catch (err) {
      console.error(err);
    } finally {
      setIsFinishing(false);
    }
  };

  const allClipsReady = episode.scenes.length > 0 && episode.scenes.every(s => s.clip_url);

  return (
    <div className="space-y-6 max-w-6xl mx-auto">
      {/* Top Banner */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <Film className="w-5 h-5 text-cyan-400" />
            <h2 className="text-base font-bold text-white">Checkpoint 4: 9:16 Scene Clips Assembly</h2>
            {videoAccel && (
              <span
                title={`Encoder: ${videoAccel.encoder} · Batch concurrency: ${videoAccel.recommended_concurrency}x`}
                className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-lg text-[10px] font-semibold border ${
                  videoAccel.backend === 'nvenc'
                    ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                    : 'bg-slate-800 text-slate-300 border-slate-700'
                }`}
              >
                <Zap className="w-3 h-3" />
                <span>
                  {videoAccel.label} · {videoAccel.recommended_concurrency}x Parallel
                </span>
              </span>
            )}
          </div>
          <p className="text-xs text-slate-400">
            Each scene is rendered via FFmpeg with subtle cinematic motion, 1-by-1 sequential dialogue bubbles synced to TTS turns, and mixed audio.
          </p>

          {/* Camera Motion & Dialogue Animation Selectors */}
          <div className="flex flex-wrap items-center gap-4 pt-1">
            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium text-slate-400 flex items-center gap-1">
                <Video className="w-3.5 h-3.5 text-cyan-400" />
                Camera Style:
              </span>
              <div className="flex items-center bg-slate-900/90 p-0.5 rounded-xl border border-slate-800 flex-wrap">
                <button
                  type="button"
                  onClick={() => setMotionStyle('speaker_focus')}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    motionStyle === 'speaker_focus'
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Slowly zooms toward each speaking character while their dialogue types, then instantly resets to normal between turns"
                >
                  <Focus className="w-3.5 h-3.5" />
                  <span>Speaker Focus</span>
                </button>
                <button
                  type="button"
                  onClick={() => setMotionStyle('push_in')}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    motionStyle === 'push_in'
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Smooth Ease-In Zoom (Default)"
                >
                  <ZoomIn className="w-3.5 h-3.5" />
                  <span>Smooth Zoom In</span>
                </button>
                <button
                  type="button"
                  onClick={() => setMotionStyle('pull_out')}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    motionStyle === 'pull_out'
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Smooth Ease-Out Zoom"
                >
                  <ZoomOut className="w-3.5 h-3.5" />
                  <span>Smooth Zoom Out</span>
                </button>
                <button
                  type="button"
                  onClick={() => setMotionStyle('static')}
                  className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    motionStyle === 'static'
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Static Camera (Zero Motion)"
                >
                  <Camera className="w-3.5 h-3.5" />
                  <span>Static</span>
                </button>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium text-slate-400 flex items-center gap-1">
                <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                Dialogue Bubbles:
              </span>
              <div className="flex items-center bg-slate-900/90 p-0.5 rounded-xl border border-slate-800">
                <button
                  type="button"
                  onClick={() => setAnimateDialogue(true)}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    animateDialogue
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Live Transcription: Dialogue text types out word-by-word inside the bubble box in sync with the TTS audio"
                >
                  <Sparkles className="w-3.5 h-3.5 text-cyan-400 animate-pulse" />
                  <span>Live Transcription</span>
                  <span className="text-[9px] px-1 py-0.2 rounded bg-cyan-500/30 text-cyan-200 font-mono">Animated</span>
                </button>
                <button
                  type="button"
                  onClick={() => setAnimateDialogue(false)}
                  className={`flex items-center gap-1.5 px-2.5 py-1 rounded-lg text-xs font-semibold transition ${
                    !animateDialogue
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 shadow-xs'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                  title="Static turn text shown one by one as each TTS turn plays"
                >
                  <MessageSquare className="w-3.5 h-3.5" />
                  <span>Static Turn Text</span>
                </button>
              </div>
            </div>

            <div className="flex items-center gap-2">
              <span className="text-[11px] font-medium text-amber-300 bg-amber-500/10 border border-amber-500/25 px-2.5 py-1 rounded-xl flex items-center gap-1.5">
                <Volume2 className="w-3.5 h-3.5 text-amber-400" />
                SFX Placement: Per-scene (Checkpoint 3)
              </span>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap">
          <button
            onClick={handleBatchRender}
            disabled={batchRendering}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium transition disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${batchRendering ? 'animate-spin' : ''}`} />
            <span>
              {batchRendering
                ? `Rendering All (${videoAccel?.backend === 'nvenc' ? 'GPU Parallel' : 'Parallel'})...`
                : 'Render All Clips'}
            </span>
          </button>

          <button
            onClick={handleBuildMasterEpisode}
            disabled={!allClipsReady || isFinishing}
            className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-white font-bold text-xs shadow-lg shadow-emerald-500/20 transition disabled:opacity-50"
          >
            <CheckCircle2 className="w-4 h-4" />
            <span>{isFinishing ? "Stitching Master Episode..." : "Build Master Episode"}</span>
            <ArrowRight className="w-4 h-4 ml-1" />
          </button>
        </div>
      </div>

      {/* Grid of 9:16 Video Cards */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {scenes.map((scene, idx) => (
          <div
            key={scene.id}
            className="bg-[#121826] border border-slate-800 rounded-2xl p-4 flex flex-col justify-between space-y-3"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="w-6 h-6 rounded-lg bg-cyan-500/10 text-cyan-400 font-bold text-xs flex items-center justify-center font-mono">
                  {idx + 1}
                </span>
                <span className="text-xs font-bold text-white truncate max-w-[150px]">
                  {scene.scene_heading || `Scene ${idx + 1}`}
                </span>
              </div>

              <button
                type="button"
                onClick={() => handleToggleApprove(scene.id, scene.clip_approved)}
                className={`flex items-center gap-1 px-2.5 py-1 rounded-lg text-[11px] font-semibold transition cursor-pointer ${
                  scene.clip_approved
                    ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/40 shadow-sm'
                    : 'bg-slate-800 text-slate-300 hover:text-white hover:bg-slate-700 border border-slate-700'
                }`}
              >
                <CheckCircle2 className={`w-3.5 h-3.5 ${scene.clip_approved ? 'text-emerald-400' : 'text-slate-400'}`} />
                <span>{scene.clip_approved ? 'Approved' : 'Approve'}</span>
              </button>
            </div>

            {/* 9:16 Video Player Card */}
            <div className="relative w-full aspect-[9/16] rounded-xl overflow-hidden bg-slate-950 border border-slate-800/80 shadow-xl flex items-center justify-center">
              {scene.clip_url ? (
                <video
                  controls
                  src={api.getMediaUrl(scene.clip_url)}
                  className="w-full h-full object-cover"
                />
              ) : (
                <div className="text-center p-4 space-y-2">
                  <Film className="w-8 h-8 text-slate-600 mx-auto" />
                  <div className="text-xs text-slate-400">Clip not rendered yet</div>
                  <div className="text-[10px] text-slate-500">Requires Image + Vocal</div>
                </div>
              )}

              {renderingSceneId === scene.id && (
                <div className="absolute inset-0 bg-black/70 backdrop-blur-xs flex flex-col items-center justify-center gap-2 text-cyan-400">
                  <RefreshCw className="w-7 h-7 animate-spin" />
                  <span className="text-xs font-semibold">Rendering with FFmpeg...</span>
                </div>
              )}
            </div>

            {/* SFX & Dialogue snippet */}
            <div className="flex items-center justify-between gap-2 text-[10px] font-mono px-2 py-1 rounded-lg bg-slate-900/80 border border-slate-800/80">
              <span className="flex items-center gap-1 text-amber-300 truncate">
                <Volume2 className="w-3 h-3 shrink-0 text-amber-400" />
                {formatSfxPlacementBadge(scene, episode.characters || [])}
              </span>
              {scene.sfx_prompt && (
                <span className="text-slate-500 truncate max-w-[110px]" title={scene.sfx_prompt}>
                  "{scene.sfx_prompt}"
                </span>
              )}
            </div>

            <div className="text-[11px] text-slate-300 font-mono line-clamp-2 bg-slate-900/60 p-2 rounded-lg border border-slate-800">
              {scene.dialogue && scene.dialogue.trim() ? scene.dialogue : 'Silent Visual Opening (no speech bubbles)'}
            </div>

            {/* Render Button */}
            <button
              onClick={() => handleRenderClip(scene.id)}
              disabled={!scene.image_url || (!scene.audio_url && Boolean(scene.dialogue && scene.dialogue.trim())) || renderingSceneId === scene.id}
              className="w-full py-2 rounded-xl bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-400 text-xs font-semibold transition disabled:opacity-40 flex items-center justify-center gap-1.5"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${renderingSceneId === scene.id ? 'animate-spin' : ''}`} />
              <span>
                {scene.clip_url ? "Re-Render Scene Clip" : "Render 9:16 Scene Clip"}
                <span className="opacity-70 text-[10px] ml-1 font-mono">
                  ({motionStyle === 'speaker_focus' ? 'Speaker Focus' : motionStyle === 'push_in' ? 'Zoom In' : motionStyle === 'pull_out' ? 'Zoom Out' : 'Static'} · {animateDialogue ? 'Live Text' : 'Static'})
                </span>
              </span>
            </button>
          </div>
        ))}
      </div>
    </div>
  );
};
