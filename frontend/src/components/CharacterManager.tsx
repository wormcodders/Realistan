import React, { useState, useEffect } from 'react';
import { Plus, Trash2, Upload, Image, AlertCircle, Mic } from 'lucide-react';
import { Character } from '../types';
import { api } from '../api/client';

interface CharacterManagerProps {
  episodeId: string;
  characters: Character[];
  narratorVoice?: string;
  onRefresh: () => void;
}

export const CharacterManager: React.FC<CharacterManagerProps> = ({
  episodeId,
  characters,
  narratorVoice,
  onRefresh
}) => {
  const [name, setName] = useState('');
  const [gender, setGender] = useState('');
  const [description, setDescription] = useState('');
  const [narratorVoiceDraft, setNarratorVoiceDraft] = useState(narratorVoice || 'Man Voice');
  const [savingNarrator, setSavingNarrator] = useState(false);
  const [refImageFile, setRefImageFile] = useState<File | null>(null);
  const [refImagePreview, setRefImagePreview] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [uploadingForId, setUploadingForId] = useState<string | null>(null);
  const [editingGender, setEditingGender] = useState<{ [id: string]: string }>({});

  useEffect(() => {
    setNarratorVoiceDraft(narratorVoice || 'Man Voice');
  }, [narratorVoice]);

  const handleSaveNarratorVoice = async (val: string) => {
    const cleaned = val.trim() || 'Man Voice';
    setNarratorVoiceDraft(cleaned);
    if (cleaned === (narratorVoice || 'Man Voice')) return;
    try {
      setSavingNarrator(true);
      await api.updateEpisode(episodeId, { narrator_voice: cleaned });
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setSavingNarrator(false);
    }
  };

  useEffect(() => {
    return () => {
      if (refImagePreview) {
        URL.revokeObjectURL(refImagePreview);
      }
    };
  }, [refImagePreview]);

  const handleSelectRefFile = (file: File | null) => {
    if (refImagePreview) {
      URL.revokeObjectURL(refImagePreview);
    }
    if (file) {
      setRefImageFile(file);
      setRefImagePreview(URL.createObjectURL(file));
      setFormError(null);
    } else {
      setRefImageFile(null);
      setRefImagePreview(null);
    }
  };

  const handleAddCharacter = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setFormError('Character name is required.');
      return;
    }
    if (!refImageFile) {
      setFormError('Character reference image is required.');
      return;
    }
    if (!gender.trim()) {
      setFormError('Voice gender (e.g. Indian Woman) is required for OpenRouter Fish Audio TTS.');
      return;
    }

    try {
      setIsSubmitting(true);
      setFormError(null);
      const created = await api.createCharacter(episodeId, {
        name: name.trim(),
        gender: gender.trim(),
        description: description.trim()
      });
      await api.uploadCharacterReference(created.id, refImageFile);

      setName('');
      setGender('');
      setDescription('');
      handleSelectRefFile(null);
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setFormError(err.response?.data?.detail || err.message || 'Failed to add character');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleUpdateGender = async (charId: string, newGender: string) => {
    try {
      await api.updateCharacter(charId, { gender: newGender.trim() });
      onRefresh();
    } catch (err) {
      console.error(err);
    }
  };

  const handleUploadReference = async (id: string, file: File) => {
    try {
      setUploadingForId(id);
      await api.uploadCharacterReference(id, file);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setUploadingForId(null);
    }
  };

  const handleDelete = async (id: string) => {
    if (confirm("Delete this character from project?")) {
      await api.deleteCharacter(id);
      onRefresh();
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-base font-bold text-white">Project Character Cast</h3>
          <p className="text-xs text-slate-400">
            Define each character's name, reference portrait (required), and voice gender (e.g. <code className="text-cyan-400">Indian Woman</code>) used as the <code className="text-cyan-400">Gender : dialogue</code> prefix for OpenRouter Fish Audio TTS.
          </p>
        </div>
      </div>

      {/* Opening Scene Narrator Voice Setup (Separate from Character Cast Voices) */}
      <div className="bg-[#121826] border border-amber-500/25 rounded-2xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <Mic className="w-4 h-4 text-amber-400" />
            <span className="text-xs font-bold text-white uppercase tracking-wider">
              Opening Narrator Voice (Storyteller)
            </span>
            <span className="text-[10px] px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30 font-medium">
              Voiceover + Bottom Subtitle
            </span>
          </div>
          <p className="text-[11px] text-slate-400">
            Separate from character voices. Speaks opening narration scenes (default: <code className="text-amber-300">Man Voice</code>) as <code className="text-slate-300">{narratorVoiceDraft || 'Man Voice'} : [storytelling] *narration*</code>.
          </p>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <input
            type="text"
            list="narrator-voice-presets"
            value={narratorVoiceDraft}
            onChange={e => setNarratorVoiceDraft(e.target.value)}
            onBlur={e => handleSaveNarratorVoice(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') {
                e.preventDefault();
                e.currentTarget.blur();
              }
            }}
            placeholder="Man Voice"
            className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-700 text-xs font-semibold text-amber-300 placeholder:text-slate-500 focus:outline-none focus:border-amber-400 w-52"
          />
          <datalist id="narrator-voice-presets">
            <option value="Man Voice" />
            <option value="Deep Male Storyteller" />
            <option value="Indian Man Narrator" />
            <option value="Warm Male Narrator" />
            <option value="Cinematic Male Voice" />
          </datalist>
          <button
            type="button"
            onClick={() => handleSaveNarratorVoice(narratorVoiceDraft)}
            disabled={savingNarrator}
            className="px-3 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs font-semibold transition disabled:opacity-50"
          >
            {savingNarrator ? 'Saving...' : 'Save'}
          </button>
        </div>
      </div>

      {/* Add character card */}
      <form
        onSubmit={handleAddCharacter}
        className="bg-[#121826] border border-slate-800 rounded-2xl p-4 space-y-3"
      >
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <input
            type="text"
            value={name}
            onChange={e => setName(e.target.value)}
            placeholder="Character Name * (e.g. Priya)"
            className="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
            required
          />
          <input
            type="text"
            list="gender-persona-presets"
            value={gender}
            onChange={e => setGender(e.target.value)}
            placeholder="Voice Gender * (e.g. Indian Woman)"
            className="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
            required
          />
          <datalist id="gender-persona-presets">
            <option value="Indian Woman" />
            <option value="Indian Man" />
            <option value="Young Indian Woman" />
            <option value="Young Indian Man" />
            <option value="Elderly Indian Woman" />
            <option value="Elderly Indian Man" />
            <option value="Woman" />
            <option value="Man" />
            <option value="Young Girl" />
            <option value="Young Boy" />
          </datalist>
          <input
            type="text"
            value={description}
            onChange={e => setDescription(e.target.value)}
            placeholder="Visual details for photorealism (e.g. 28yo, saree, warm smile)"
            className="md:col-span-2 px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
          />
        </div>

        {formError && (
          <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
            <AlertCircle className="w-4 h-4 shrink-0" />
            <span>{formError}</span>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          {/* Required Reference Image Picker */}
          <label className="flex items-center gap-3 px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 hover:border-cyan-500/50 cursor-pointer transition">
            {refImagePreview ? (
              <img
                src={refImagePreview}
                alt="Character reference preview"
                className="w-8 h-8 rounded-lg object-cover border border-cyan-500/40"
              />
            ) : (
              <div className="w-8 h-8 rounded-lg bg-slate-800 flex items-center justify-center text-amber-400">
                <Image className="w-4 h-4" />
              </div>
            )}
            <div className="text-left">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                <span>{refImageFile ? refImageFile.name : 'Upload Character Reference Image'}</span>
                <span className={`text-[10px] px-1.5 py-0.2 rounded ${
                  refImageFile
                    ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                    : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                }`}>
                  {refImageFile ? 'Selected' : 'Required *'}
                </span>
              </div>
              <div className="text-[10px] text-slate-500">
                Used for visual character consistency across all 9:16 scene images
              </div>
            </div>
            <Upload className="w-3.5 h-3.5 text-cyan-400 ml-1" />
            <input
              type="file"
              accept="image/*"
              className="hidden"
              onChange={e => handleSelectRefFile(e.target.files?.[0] || null)}
            />
          </label>

          <button
            type="submit"
            disabled={isSubmitting || !name.trim() || !gender.trim() || !refImageFile}
            className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-semibold text-xs transition shadow-lg shadow-cyan-500/20 disabled:opacity-50"
          >
            <Plus className="w-4 h-4" />
            <span>{isSubmitting ? 'Saving...' : 'Add Character to Cast'}</span>
          </button>
        </div>
      </form>

      {/* Cast list */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {characters.map(char => {
          const activeGender = editingGender[char.id] !== undefined ? editingGender[char.id] : (char.gender || '');
          return (
            <div
              key={char.id}
              className="bg-[#121826] border border-slate-800 rounded-2xl p-4 flex flex-col justify-between space-y-3"
            >
              <div className="flex items-start justify-between">
                <div>
                  <div className="flex items-center gap-2">
                    <h4 className="font-bold text-white text-sm">{char.name}</h4>
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">
                      {char.tag}
                    </span>
                    <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 uppercase">
                      Slot S{char.speaker_slot}
                    </span>
                  </div>
                  <p className="text-xs text-slate-400 mt-1 line-clamp-2">
                    {char.description || "No visual description yet"}
                  </p>
                  <div className="mt-2 space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0">
                        Voice Gender:
                      </span>
                      <input
                        type="text"
                        list="gender-persona-presets"
                        value={activeGender}
                        onChange={e => setEditingGender(prev => ({ ...prev, [char.id]: e.target.value }))}
                        onBlur={e => {
                          const val = e.target.value;
                          if (val.trim() !== (char.gender || '').trim()) {
                            handleUpdateGender(char.id, val);
                          }
                        }}
                        onKeyDown={e => {
                          if (e.key === 'Enter') {
                            e.currentTarget.blur();
                          }
                        }}
                        placeholder="e.g. Indian Woman"
                        className="px-2 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-cyan-300 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500 w-44"
                      />
                    </div>
                    <div className="text-[10px] font-mono text-slate-500">
                      TTS format: <span className="text-slate-300">{activeGender.trim() || char.name} : *dialogue*</span>
                    </div>
                  </div>
                </div>

                <button
                  onClick={() => handleDelete(char.id)}
                  className="p-1.5 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>

              {/* Reference Image Section (Required) */}
              <div className="pt-2 border-t border-slate-800/80">
                <div className={`rounded-xl p-2.5 flex items-center justify-between border ${
                  char.reference_image_url
                    ? 'bg-slate-900/60 border-slate-800'
                    : 'bg-amber-950/20 border-amber-500/30'
                }`}>
                  <div className="flex items-center gap-2.5 truncate">
                    {char.reference_image_url ? (
                      <img
                        src={api.getMediaUrl(char.reference_image_url)}
                        alt={char.name}
                        className="w-10 h-10 rounded-lg object-cover border border-slate-700"
                      />
                    ) : (
                      <div className="w-10 h-10 rounded-lg bg-slate-800 flex items-center justify-center text-amber-400">
                        <Image className="w-4 h-4" />
                      </div>
                    )}
                    <div className="truncate">
                      <div className="text-[11px] font-medium text-slate-200 truncate">
                        Reference Photo
                      </div>
                      <div className={`text-[10px] font-medium ${
                        char.reference_image_url ? 'text-emerald-400' : 'text-amber-300'
                      }`}>
                        {uploadingForId === char.id
                          ? 'Uploading...'
                          : char.reference_image_url
                          ? 'Attached'
                          : 'Required — Upload photo'}
                      </div>
                    </div>
                  </div>

                  <label className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[11px] font-medium cursor-pointer transition flex items-center gap-1.5 shrink-0">
                    <Upload className="w-3.5 h-3.5" />
                    <span>{char.reference_image_url ? 'Replace' : 'Upload'}</span>
                    <input
                      type="file"
                      accept="image/*"
                      className="hidden"
                      onChange={e => {
                        if (e.target.files?.[0]) handleUploadReference(char.id, e.target.files[0]);
                      }}
                    />
                  </label>
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
