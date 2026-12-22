import React, { useState } from 'react';
import { ArrowRight, Film, Sparkles, Edit3, Image as ImageIcon, Upload, Trash2 } from 'lucide-react';
import { Episode, GlobalCharacter } from '../types';
import { api } from '../api/client';
import { NavigationStepper } from './NavigationStepper';
import { CharacterManager } from './CharacterManager';
import { OrchestratorView } from './OrchestratorView';
import { ScreenplayView } from './ScreenplayView';
import { MediaStudioView } from './MediaStudioView';
import { ClipsStudioView } from './ClipsStudioView';
import { FinalEpisodeView } from './FinalEpisodeView';

interface EpisodeStudioProps {
  episode: Episode;
  globalCast: GlobalCharacter[];
  onOpenGlobalCast: () => void;
  onRefresh: () => void;
  onBackToDashboard?: () => void;
  onOpenModuleManager?: () => void;
}

export const EpisodeStudio: React.FC<EpisodeStudioProps> = ({
  episode,
  globalCast,
  onOpenGlobalCast,
  onRefresh,
  onBackToDashboard,
  onOpenModuleManager
}) => {
  // Step mapping:
  // 0: Cast & Setup
  // 1: Story Outline
  // 2: Scene Screenplay
  // 3: Media Studio
  // 4: Scene Clips
  // 5: Master Episode
  const getInitialStep = (step: string): number => {
    switch (step) {
      case 'COMPLETED': return 5;
      case 'CLIPS_REVIEW': return 4;
      case 'MEDIA_REVIEW': return 3;
      case 'SCRIPT_REVIEW': return 2;
      case 'OUTLINE_REVIEW': return 1;
      default: return 0;
    }
  };

  const [activeStep, setActiveStep] = useState<number>(getInitialStep(episode.current_step));
  const [autoGenerateSlides, setAutoGenerateSlides] = useState<boolean>(false);
  const [editingTitle, setEditingTitle] = useState(false);
  const [newTitle, setNewTitle] = useState(episode.title || '');

  const maxUnlockedStep = getInitialStep(episode.current_step);

  const handleSaveTitle = async () => {
    if (newTitle.trim()) {
      await api.updateEpisode(episode.id, { title: newTitle.trim() });
      setEditingTitle(false);
      onRefresh();
    }
  };

  const handleCoverUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files?.[0]) {
      await api.uploadCover(episode.id, e.target.files[0]);
      onRefresh();
    }
  };

  const handleDeleteEpisode = async () => {
    const confirmed = window.confirm(
      `Are you sure you want to delete episode "${episode.title || 'Untitled'}"?\n\nThis will permanently remove all characters, screenplay scenes, and generated media.`
    );
    if (!confirmed) return;
    try {
      await api.deleteEpisode(episode.id);
      onRefresh();
      if (onBackToDashboard) onBackToDashboard();
    } catch (err) {
      console.error("Failed to delete episode:", err);
      alert("Failed to delete episode.");
    }
  };

  return (
    <div className="flex flex-col min-h-[calc(100vh-65px)]">
      {/* Top Navigation Stepper */}
      <NavigationStepper
        currentStep={activeStep}
        onSelectStep={setActiveStep}
        maxUnlockedStep={maxUnlockedStep}
      />

      {/* Episode Header Sub-bar */}
      <div className="bg-[#0e1320] border-b border-slate-800/80 px-6 py-3">
        <div className="max-w-6xl mx-auto flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-center gap-3">
            {/* Cover thumbnail */}
            <div className="relative group w-9 h-12 rounded-lg bg-slate-900 border border-slate-800 shrink-0 overflow-hidden">
              {episode.cover_image_url ? (
                <img
                  src={api.getMediaUrl(episode.cover_image_url)}
                  alt="Cover"
                  className="w-full h-full object-cover"
                />
              ) : (
                <div className="w-full h-full flex items-center justify-center text-slate-600">
                  <Film className="w-4 h-4" />
                </div>
              )}
              <label className="absolute inset-0 bg-black/60 opacity-0 group-hover:opacity-100 flex items-center justify-center cursor-pointer transition">
                <Upload className="w-3.5 h-3.5 text-white" />
                <input type="file" accept="image/*" onChange={handleCoverUpload} className="hidden" />
              </label>
            </div>

            {/* Title */}
            <div>
              {editingTitle ? (
                <div className="flex items-center gap-2">
                  <input
                    type="text"
                    value={newTitle}
                    onChange={e => setNewTitle(e.target.value)}
                    className="px-2 py-0.5 rounded bg-slate-900 border border-slate-700 text-sm font-bold text-white focus:outline-none"
                    autoFocus
                  />
                  <button
                    onClick={handleSaveTitle}
                    className="text-xs text-cyan-400 font-semibold px-2 py-0.5 rounded bg-cyan-500/10"
                  >
                    Save
                  </button>
                </div>
              ) : (
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-extrabold text-white tracking-tight">
                    {episode.title || "Untitled Episode"}
                  </h2>
                  <button
                    onClick={() => setEditingTitle(true)}
                    className="text-slate-500 hover:text-slate-300 p-1 rounded"
                  >
                    <Edit3 className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}
              <p className="text-xs text-slate-400">
                Portrait 9:16 Format • {episode.characters.length} Cast Members • {episode.scenes.length} Scenes
              </p>
            </div>
          </div>

          {/* Actions on right */}
          <div className="flex items-center gap-2 self-start sm:self-auto">
            <button
              onClick={handleDeleteEpisode}
              className="flex items-center gap-1.5 px-3 py-1.5 rounded-xl border border-slate-850 hover:border-rose-500/40 text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 text-xs transition"
              title="Delete Episode"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete Episode</span>
            </button>

            {/* Quick jump next button */}
            {activeStep === 0 && (
              <button
                onClick={() => setActiveStep(1)}
                disabled={episode.characters.some(c => !c.reference_image_url)}
                title={
                  episode.characters.some(c => !c.reference_image_url)
                    ? 'Every cast character must have a reference photo before proceeding'
                    : 'Proceed to Story Intake'
                }
                className="flex items-center gap-1.5 px-4 py-1.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-bold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50 disabled:cursor-not-allowed"
              >
                <span>Proceed to Story Intake</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Main Studio Viewport */}
      <main className="flex-1 p-6">
        {activeStep === 0 && (
          <div className="max-w-4xl mx-auto space-y-6">
            <CharacterManager
              episodeId={episode.id}
              characters={episode.characters}
              globalCast={globalCast}
              onOpenGlobalCast={onOpenGlobalCast}
              narratorVoice={episode.narrator_voice}
              narratorVoiceId={episode.narrator_voice_id}
              onRefresh={onRefresh}
            />
          </div>
        )}

        {activeStep === 1 && (
          <OrchestratorView
            episode={episode}
            onOutlineApproved={(updated, options) => {
              setAutoGenerateSlides(Boolean(options?.autoGenerateAll));
              onRefresh();
              setActiveStep(2);
            }}
            onRefresh={onRefresh}
            onOpenModuleManager={onOpenModuleManager}
          />
        )}

        {activeStep === 2 && (
          <ScreenplayView
            episode={episode}
            autoStartSequential={autoGenerateSlides}
            onAutoStartConsumed={() => setAutoGenerateSlides(false)}
            onProceedToMedia={() => {
              onRefresh();
              setActiveStep(3);
            }}
            onRefresh={onRefresh}
          />
        )}

        {activeStep === 3 && (
          <MediaStudioView
            episode={episode}
            onProceedToClips={() => {
              onRefresh();
              setActiveStep(4);
            }}
            onRefresh={onRefresh}
          />
        )}

        {activeStep === 4 && (
          <ClipsStudioView
            episode={episode}
            onProceedToMaster={() => {
              onRefresh();
              setActiveStep(5);
            }}
            onRefresh={onRefresh}
          />
        )}

        {activeStep === 5 && (
          <FinalEpisodeView
            episode={episode}
            onRefresh={onRefresh}
          />
        )}
      </main>
    </div>
  );
};
