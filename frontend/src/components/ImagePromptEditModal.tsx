import React, { useState, useEffect } from 'react';
import { X, Sparkles, RefreshCw, Check, Image as ImageIcon, MessageSquare, AlertCircle } from 'lucide-react';
import { Scene, Character } from '../types';
import { api } from '../api/client';

interface ImagePromptEditModalProps {
  scene: Scene;
  characters?: Character[];
  isOpen: boolean;
  onClose: () => void;
  onRegenerate: (newPrompt: string) => Promise<void>;
  onSavePromptOnly?: (newPrompt: string) => Promise<void>;
}

export const ImagePromptEditModal: React.FC<ImagePromptEditModalProps> = ({
  scene,
  characters = [],
  isOpen,
  onClose,
  onRegenerate,
  onSavePromptOnly
}) => {
  const [prompt, setPrompt] = useState<string>(scene.image_prompt || '');
  const [isSubmitting, setIsSubmitting] = useState(false);

  useEffect(() => {
    if (isOpen) {
      setPrompt(scene.image_prompt || '');
      setIsSubmitting(false);
    }
  }, [isOpen, scene]);

  if (!isOpen) return null;

  const handleRegenClick = async () => {
    if (!prompt.trim() || isSubmitting) return;
    try {
      setIsSubmitting(true);
      await onRegenerate(prompt.trim());
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleSaveOnlyClick = async () => {
    if (!prompt.trim() || isSubmitting) return;
    try {
      setIsSubmitting(true);
      if (onSavePromptOnly) {
        await onSavePromptOnly(prompt.trim());
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/80 backdrop-blur-md animate-fade-in">
      <div className="bg-[#121826] border border-slate-800 rounded-3xl max-w-2xl w-full flex flex-col overflow-hidden shadow-2xl">
        {/* Modal Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b border-slate-800/80 bg-slate-900/40">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-cyan-500/10 border border-cyan-500/20 flex items-center justify-center text-cyan-400">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-white flex items-center gap-2">
                Edit Image Prompt & Regenerate
                <span className="text-[10px] px-2 py-0.5 rounded-full bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 font-mono">
                  Scene {scene.scene_number}
                </span>
              </h3>
              <p className="text-xs text-slate-400">
                {scene.scene_heading || `Scene ${scene.scene_number}`}
              </p>
            </div>
          </div>

          <button
            onClick={onClose}
            disabled={isSubmitting}
            className="p-2 rounded-xl text-slate-400 hover:text-white hover:bg-slate-800/60 transition disabled:opacity-50 cursor-pointer"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Modal Body */}
        <div className="p-6 space-y-4 max-h-[75vh] overflow-y-auto">
          {/* Context Snippet */}
          <div className="p-3.5 rounded-2xl bg-slate-900/70 border border-slate-800 space-y-2">
            <div className="flex items-center justify-between text-xs text-slate-400">
              <span className="flex items-center gap-1 font-medium text-slate-300">
                <MessageSquare className="w-3.5 h-3.5 text-cyan-400" />
                Scene Dialogue Context:
              </span>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-slate-800 text-slate-300">
                Speaker: {scene.speaker}
              </span>
            </div>
            <p className="text-xs text-slate-200 italic line-clamp-2 bg-slate-950/60 p-2 rounded-lg border border-slate-850 font-mono">
              {scene.dialogue || '(No dialogue in this scene)'}
            </p>
          </div>

          {/* Editable Prompt Area */}
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <label className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
                <ImageIcon className="w-4 h-4 text-cyan-400" />
                Image Generation Prompt (9:16 Portrait)
              </label>
              <span className="text-[10px] font-mono text-slate-400">
                {prompt.length} characters
              </span>
            </div>

            <textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              disabled={isSubmitting}
              rows={7}
              placeholder="Describe the visual scene in detail: characters, clothing, expression, background, lighting, camera angle..."
              className="w-full p-3.5 rounded-2xl bg-slate-950 border border-slate-700/80 focus:border-cyan-400 focus:ring-1 focus:ring-cyan-400/30 text-slate-100 text-xs leading-relaxed resize-none focus:outline-none transition shadow-inner font-mono"
            />

            <div className="flex items-center justify-between text-[11px] text-slate-400 pt-1">
              <span className="flex items-center gap-1 text-[11px] text-cyan-400/90">
                <AlertCircle className="w-3 h-3 text-cyan-400" />
                Mention character tags (e.g. {characters.map(c => c.tag).filter(Boolean).join(', ') || '@character'}) to condition character faces.
              </span>

              {scene.image_prompt !== prompt && (
                <button
                  type="button"
                  onClick={() => setPrompt(scene.image_prompt || '')}
                  className="text-[10px] text-amber-400 hover:underline cursor-pointer"
                >
                  Reset to current
                </button>
              )}
            </div>
          </div>
        </div>

        {/* Modal Footer */}
        <div className="flex items-center justify-between px-6 py-4 border-t border-slate-800 bg-slate-900/40">
          <button
            onClick={onClose}
            disabled={isSubmitting}
            className="px-4 py-2 rounded-xl text-xs font-semibold text-slate-300 hover:text-white hover:bg-slate-800 transition disabled:opacity-50 cursor-pointer"
          >
            Cancel
          </button>

          <div className="flex items-center gap-2">
            {onSavePromptOnly && (
              <button
                type="button"
                onClick={handleSaveOnlyClick}
                disabled={isSubmitting || !prompt.trim()}
                className="px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-750 border border-slate-700 text-slate-200 text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
              >
                <Check className="w-3.5 h-3.5 inline mr-1 text-slate-400" />
                Save Prompt Only
              </button>
            )}

            <button
              type="button"
              onClick={handleRegenClick}
              disabled={isSubmitting || !prompt.trim()}
              className="flex items-center gap-1.5 px-5 py-2.5 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-black font-bold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50 cursor-pointer"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isSubmitting ? 'animate-spin' : ''}`} />
              <span>{isSubmitting ? 'Regenerating...' : 'Regen'}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
