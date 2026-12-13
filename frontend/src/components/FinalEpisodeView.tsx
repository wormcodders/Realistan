import React, { useState, useEffect } from 'react';
import { Film, Download, CheckCircle2, RefreshCw, Sparkles, Layers, Play, Check } from 'lucide-react';
import { Episode } from '../types';
import { api } from '../api/client';

interface FinalEpisodeViewProps {
  episode: Episode;
  onRefresh: () => void;
}

export const FinalEpisodeView: React.FC<FinalEpisodeViewProps> = ({
  episode,
  onRefresh
}) => {
  const [isRebuilding, setIsRebuilding] = useState(false);
  const [masterUrl, setMasterUrl] = useState<string | null>(episode.master_video_url || null);

  useEffect(() => {
    if (episode.master_video_url) {
      setMasterUrl(episode.master_video_url);
    }
  }, [episode.master_video_url]);

  const handleRebuild = async () => {
    try {
      setIsRebuilding(true);
      const res = await api.renderFinalEpisode(episode.id);
      setMasterUrl(res.master_video_url);
      onRefresh();
    } catch (err) {
      console.error("Failed to render master episode:", err);
    } finally {
      setIsRebuilding(false);
    }
  };

  // If no master video exists yet but scene clips are all rendered, auto-render master episode
  useEffect(() => {
    const currentMaster = masterUrl || episode.master_video_url;
    const allClipsReady = episode.scenes.length > 0 && episode.scenes.every(s => s.clip_url);
    if (!currentMaster && !isRebuilding && allClipsReady) {
      handleRebuild();
    }
  }, [masterUrl, episode.master_video_url, episode.scenes]);

  const currentMasterPath = masterUrl || episode.master_video_url;
  const videoSrc = currentMasterPath ? api.getMediaUrl(currentMasterPath) : null;

  return (
    <div className="space-y-6 max-w-4xl mx-auto animate-fade-in">
      {/* Title Card */}
      <div className="bg-[#121826] border border-slate-800 rounded-2xl p-6 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <CheckCircle2 className="w-5 h-5 text-emerald-400" />
            <h2 className="text-lg font-extrabold text-white">Episode Production Complete!</h2>
          </div>
          <p className="text-xs text-slate-400 mt-1">
            All {episode.scenes.length} cinematic scene moments stitched into a continuous 9:16 portrait master video with mixed dialogue vocals and sound effects.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={handleRebuild}
            disabled={isRebuilding}
            className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold transition disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isRebuilding ? 'animate-spin text-cyan-400' : ''}`} />
            <span>{isRebuilding ? 'Stitching Episode...' : 'Re-Stitch Episode'}</span>
          </button>

          {videoSrc && (
            <a
              href={videoSrc}
              download={`${episode.title || 'episode'}_full_master.mp4`}
              className="flex items-center gap-2 px-5 py-2 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white font-bold text-xs shadow-lg shadow-cyan-500/20 transition"
            >
              <Download className="w-4 h-4" />
              <span>Download Master MP4</span>
            </a>
          )}
        </div>
      </div>

      {/* Main 9:16 Master Player & Metadata */}
      <div className="grid grid-cols-1 md:grid-cols-12 gap-6 items-start">
        {/* Video Player */}
        <div className="md:col-span-6 flex justify-center">
          <div className="w-full max-w-[340px] aspect-[9/16] rounded-2xl overflow-hidden bg-black border border-slate-800 shadow-2xl relative">
            {isRebuilding ? (
              <div className="w-full h-full flex flex-col items-center justify-center p-6 text-center text-slate-400 bg-slate-950/90">
                <RefreshCw className="w-10 h-10 mb-3 text-cyan-400 animate-spin" />
                <span className="text-sm font-bold text-white">Stitching Master Episode...</span>
                <span className="text-xs text-slate-500 mt-1.5 max-w-[200px]">
                  Concatenating all {episode.scenes.length} scene clips into full portrait video
                </span>
              </div>
            ) : videoSrc ? (
              <>
                <video
                  key={videoSrc}
                  controls
                  autoPlay
                  src={videoSrc}
                  className="w-full h-full object-cover"
                />
                <div className="absolute top-3 left-3 bg-black/75 backdrop-blur-md border border-cyan-500/30 rounded-lg px-2.5 py-1 flex items-center gap-1.5 shadow-lg pointer-events-none">
                  <Film className="w-3.5 h-3.5 text-cyan-400" />
                  <span className="text-[10px] font-bold text-white tracking-wide uppercase">
                    Full Master Video ({episode.scenes.length} Scenes)
                  </span>
                </div>
              </>
            ) : (
              <div className="w-full h-full flex flex-col items-center justify-center p-6 text-center text-slate-500">
                <Film className="w-10 h-10 mb-2 text-slate-600" />
                <span className="text-sm font-medium text-slate-300">Master video not assembled yet</span>
                <button
                  onClick={handleRebuild}
                  className="mt-3 px-3 py-1.5 rounded-lg bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 text-xs font-semibold hover:bg-cyan-500/30 transition"
                >
                  Assemble Master Video Now
                </button>
              </div>
            )}
          </div>
        </div>

        {/* Episode Info & Breakdown */}
        <div className="md:col-span-6 space-y-4">
          <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-3">
            <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 uppercase tracking-wider">
              Master Manifest
            </span>
            <h3 className="text-xl font-extrabold text-white">{episode.title || "Untitled Episode"}</h3>
            <p className="text-xs text-slate-300 leading-relaxed">{episode.premise}</p>
          </div>

          <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-3">
            <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">Production Stats</div>
            <div className="grid grid-cols-2 gap-3">
              <div className="bg-slate-900/60 p-3 rounded-xl border border-slate-800/80">
                <div className="text-[11px] text-slate-400">Total Scenes Stitched</div>
                <div className="text-lg font-bold text-white mt-0.5">{episode.scenes.length} Scenes</div>
              </div>

              <div className="bg-slate-900/60 p-3 rounded-xl border border-slate-800/80">
                <div className="text-[11px] text-slate-400">Cast Members</div>
                <div className="text-lg font-bold text-cyan-400 mt-0.5">{episode.characters.length}</div>
              </div>

              <div className="bg-slate-900/60 p-3 rounded-xl border border-slate-800/80">
                <div className="text-[11px] text-slate-400">Aspect Ratio</div>
                <div className="text-lg font-bold text-amber-400 mt-0.5">9:16 Portrait</div>
              </div>

              <div className="bg-slate-900/60 p-3 rounded-xl border border-slate-800/80">
                <div className="text-[11px] text-slate-400">Audio Setup</div>
                <div className="text-lg font-bold text-emerald-400 mt-0.5">Vocal + SFX Mix</div>
              </div>
            </div>
          </div>

          {/* Scene Tracklist */}
          <div className="bg-[#121826] border border-slate-800 rounded-2xl p-5 space-y-2.5">
            <div className="text-xs font-bold text-slate-300 uppercase tracking-wider">
              Stitched Scene Sequence
            </div>
            <div className="space-y-1.5 max-h-48 overflow-y-auto pr-1">
              {episode.scenes.map((s) => (
                <div
                  key={s.id}
                  className="flex items-center justify-between text-xs px-3 py-2 rounded-lg bg-slate-900/50 border border-slate-800/60"
                >
                  <div className="flex items-center gap-2 truncate mr-2">
                    <span className="font-mono text-[11px] text-cyan-400">Scene {s.scene_number}</span>
                    <span className="text-slate-400 truncate">({s.speaker}): "{s.dialogue}"</span>
                  </div>
                  <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20 flex-shrink-0">
                    Stitched
                  </span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
