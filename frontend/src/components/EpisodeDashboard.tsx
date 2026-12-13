import React, { useState } from 'react';
import { Plus, Film, Clock, ArrowRight, Upload, Sparkles, Image as ImageIcon, Trash2 } from 'lucide-react';
import { Episode } from '../types';
import { api } from '../api/client';

interface EpisodeDashboardProps {
  episodes: Episode[];
  onSelectEpisode: (episode: Episode) => void;
  onRefresh: () => void;
}

export const EpisodeDashboard: React.FC<EpisodeDashboardProps> = ({
  episodes,
  onSelectEpisode,
  onRefresh
}) => {
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [title, setTitle] = useState('');
  const [premise, setPremise] = useState('');
  const [coverFile, setCoverFile] = useState<File | null>(null);
  const [coverPreview, setCoverPreview] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [deletingId, setDeletingId] = useState<string | null>(null);

  const handleDeleteEpisode = async (e: React.MouseEvent, episode: Episode) => {
    e.stopPropagation();
    const confirmed = window.confirm(
      `Are you sure you want to delete episode "${episode.title || 'Untitled'}"?\n\nThis will permanently delete all associated characters, scenes, and generated media.`
    );
    if (!confirmed) return;

    try {
      setDeletingId(episode.id);
      await api.deleteEpisode(episode.id);
      onRefresh();
    } catch (err) {
      console.error("Failed to delete episode:", err);
      alert("Failed to delete episode. Please check backend logs.");
    } finally {
      setDeletingId(null);
    }
  };

  const handleCoverSelect = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files?.[0]) {
      const file = e.target.files[0];
      setCoverFile(file);
      setCoverPreview(URL.createObjectURL(file));
    }
  };

  const handleCreateEpisode = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setIsSubmitting(true);
      const newEp = await api.createEpisode({
        title: title.trim() || undefined,
        premise: premise.trim() || undefined
      });

      if (coverFile) {
        await api.uploadCover(newEp.id, coverFile);
      }

      onRefresh();
      setShowCreateModal(false);
      setTitle('');
      setPremise('');
      setCoverFile(null);
      setCoverPreview(null);
      onSelectEpisode(newEp);
    } catch (err) {
      console.error(err);
    } finally {
      setIsSubmitting(false);
    }
  };

  const getStageBadge = (step: string) => {
    switch (step) {
      case 'COMPLETED':
        return <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 text-[10px] font-bold">COMPLETED</span>;
      case 'CLIPS_REVIEW':
        return <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-400 border border-amber-500/30 text-[10px] font-bold">CLIPS READY</span>;
      case 'MEDIA_REVIEW':
        return <span className="px-2 py-0.5 rounded bg-cyan-500/15 text-cyan-400 border border-cyan-500/30 text-[10px] font-bold">MEDIA STUDIO</span>;
      case 'SCRIPT_REVIEW':
        return <span className="px-2 py-0.5 rounded bg-blue-500/15 text-blue-400 border border-blue-500/30 text-[10px] font-bold">SCRIPT READY</span>;
      default:
        return <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700 text-[10px] font-bold">SETUP</span>;
    }
  };

  return (
    <div className="max-w-6xl mx-auto space-y-8 py-8 px-4">
      {/* Top Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-black text-white tracking-tight">Episode Productions</h1>
          <p className="text-xs text-slate-400 mt-1">
            Produce narrative 9:16 portrait video episodes with characters, cloned vocals, and cached sound effects.
          </p>
        </div>

        <button
          onClick={() => setShowCreateModal(true)}
          className="flex items-center gap-2 px-5 py-2.5 rounded-xl bg-gradient-to-r from-cyan-500 to-blue-600 hover:from-cyan-400 hover:to-blue-500 text-white font-bold text-xs shadow-lg shadow-cyan-500/20 transition self-start sm:self-auto"
        >
          <Plus className="w-4 h-4" />
          <span>New Episode</span>
        </button>
      </div>

      {/* Episode Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {episodes.map(ep => (
          <div
            key={ep.id}
            onClick={() => onSelectEpisode(ep)}
            className="group bg-[#121826] border border-slate-800 hover:border-cyan-500/50 rounded-2xl p-4 flex flex-col justify-between space-y-4 cursor-pointer transition shadow-lg hover:shadow-cyan-500/5"
          >
            {/* Top row */}
            <div className="flex items-start gap-3">
              <div className="w-16 h-24 rounded-xl bg-slate-900 border border-slate-800 shrink-0 overflow-hidden flex items-center justify-center">
                {ep.cover_image_url ? (
                  <img
                    src={api.getMediaUrl(ep.cover_image_url)}
                    alt={ep.title || 'Cover'}
                    className="w-full h-full object-cover group-hover:scale-105 transition"
                  />
                ) : (
                  <Film className="w-6 h-6 text-slate-600" />
                )}
              </div>

              <div className="flex-1 min-w-0">
                <div className="flex items-center justify-between gap-1 mb-1">
                  {getStageBadge(ep.current_step)}
                  <div className="flex items-center gap-1.5">
                    <span className="text-[10px] text-slate-500 font-mono">9:16</span>
                    <button
                      type="button"
                      onClick={(e) => handleDeleteEpisode(e, ep)}
                      disabled={deletingId === ep.id}
                      className="p-1 rounded-md text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 transition opacity-80 group-hover:opacity-100"
                      title="Delete Episode"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <h3 className="font-bold text-white text-sm truncate group-hover:text-cyan-400 transition">
                  {ep.title || "Untitled Episode"}
                </h3>
                <p className="text-xs text-slate-400 mt-1 line-clamp-2">
                  {ep.premise || "No premise specified yet."}
                </p>
              </div>
            </div>

            {/* Bottom info */}
            <div className="pt-3 border-t border-slate-800/80 flex items-center justify-between text-xs text-slate-400">
              <div className="flex items-center gap-3 text-[11px]">
                <span>{ep.characters.length} Cast</span>
                <span>•</span>
                <span>{ep.scenes.length} Scenes</span>
              </div>
              <div className="flex items-center gap-1 text-cyan-400 font-semibold text-xs group-hover:translate-x-0.5 transition">
                <span>Enter Studio</span>
                <ArrowRight className="w-3.5 h-3.5" />
              </div>
            </div>
          </div>
        ))}

        {episodes.length === 0 && (
          <div className="col-span-full py-16 text-center space-y-3 bg-[#121826]/40 border border-dashed border-slate-800 rounded-2xl">
            <Film className="w-10 h-10 text-slate-600 mx-auto" />
            <h3 className="text-sm font-bold text-slate-300">No episodes created yet</h3>
            <p className="text-xs text-slate-500 max-w-sm mx-auto">
              Initialize your first project to start casting characters and generating video episodes.
            </p>
            <button
              onClick={() => setShowCreateModal(true)}
              className="px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-semibold text-xs transition"
            >
              Create First Episode
            </button>
          </div>
        )}
      </div>

      {/* Episode Initialization Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/75 backdrop-blur-sm">
          <div className="bg-[#121826] border border-slate-800 rounded-2xl w-full max-w-lg overflow-hidden shadow-2xl">
            <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Sparkles className="w-5 h-5 text-cyan-400" />
                <h3 className="font-bold text-white text-base">Initialize New Episode</h3>
              </div>
              <button
                onClick={() => setShowCreateModal(false)}
                className="text-slate-400 hover:text-white"
              >
                ✕
              </button>
            </div>

            <form onSubmit={handleCreateEpisode} className="p-6 space-y-4">
              <div>
                <label className="text-xs font-semibold text-slate-300 block mb-1">
                  Episode Title <span className="text-slate-500 font-normal">(Optional, editable anytime)</span>
                </label>
                <input
                  type="text"
                  value={title}
                  onChange={e => setTitle(e.target.value)}
                  placeholder="e.g. Neon Shadows: Chapter One"
                  className="w-full px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white focus:outline-none focus:border-cyan-500"
                />
              </div>

              <div>
                <label className="text-xs font-semibold text-slate-300 block mb-1">
                  Story Premise & Requirements
                </label>
                <textarea
                  value={premise}
                  onChange={e => setPremise(e.target.value)}
                  placeholder="General story theme, mood, or idea..."
                  rows={3}
                  className="w-full px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white focus:outline-none focus:border-cyan-500 resize-none"
                />
              </div>

              {/* Cover page upload */}
              <div>
                <label className="text-xs font-semibold text-slate-300 block mb-1">
                  Cover Page Image <span className="text-slate-500 font-normal">(Optional, editable anytime)</span>
                </label>
                <div className="flex items-center gap-3">
                  <div className="w-16 h-24 rounded-xl bg-slate-900 border border-slate-800 overflow-hidden flex items-center justify-center shrink-0">
                    {coverPreview ? (
                      <img src={coverPreview} alt="Preview" className="w-full h-full object-cover" />
                    ) : (
                      <ImageIcon className="w-6 h-6 text-slate-600" />
                    )}
                  </div>
                  <label className="flex items-center gap-2 px-3.5 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs font-medium cursor-pointer transition">
                    <Upload className="w-3.5 h-3.5" />
                    <span>Upload Cover Image</span>
                    <input type="file" accept="image/*" onChange={handleCoverSelect} className="hidden" />
                  </label>
                </div>
              </div>

              <div className="pt-3 border-t border-slate-800 flex justify-end gap-3">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="px-4 py-2 rounded-xl text-xs font-medium text-slate-400 hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="px-5 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-bold text-xs shadow-lg shadow-cyan-500/20 transition disabled:opacity-50"
                >
                  {isSubmitting ? "Creating..." : "Initialize Episode"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
};
