import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Check,
  Image as ImageIcon,
  Plus,
  Sparkles,
  Trash2,
  Upload,
  Users,
  X,
} from 'lucide-react';
import { Character, FishVoiceOption, GlobalCharacter } from '../types';
import { api } from '../api/client';
import { GENDER_PERSONA_PRESETS } from '../constants/voicePresets';
import { FishVoicePickerModal } from './FishVoicePickerModal';

interface GlobalCastModalProps {
  isOpen: boolean;
  onClose: () => void;
  globalCast: GlobalCharacter[];
  onRefresh: () => void;
  activeEpisodeId?: string | null;
  activeEpisodeTitle?: string;
  episodeCharacters?: Character[];
}

type PickerTarget =
  | { kind: 'new-global' }
  | { kind: 'existing-global'; character: GlobalCharacter }
  | null;

export const GlobalCastModal: React.FC<GlobalCastModalProps> = ({
  isOpen,
  onClose,
  globalCast,
  onRefresh,
  activeEpisodeId,
  activeEpisodeTitle,
  episodeCharacters = [],
}) => {
  const [name, setName] = useState('');
  const [gender, setGender] = useState('');
  const [voiceId, setVoiceId] = useState('');
  const [description, setDescription] = useState('');
  const [refImageFile, setRefImageFile] = useState<File | null>(null);
  const [refImagePreview, setRefImagePreview] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const [uploadingForId, setUploadingForId] = useState<string | null>(null);
  const [addingToEpId, setAddingToEpId] = useState<string | null>(null);
  const [draftNames, setDraftNames] = useState<{ [id: string]: string }>({});
  const [draftDescriptions, setDraftDescriptions] = useState<{ [id: string]: string }>({});
  const [draftGenders, setDraftGenders] = useState<{ [id: string]: string }>({});
  const [draftVoiceIds, setDraftVoiceIds] = useState<{ [id: string]: string }>({});
  const [pickerTarget, setPickerTarget] = useState<PickerTarget>(null);
  const [voiceTitles, setVoiceTitles] = useState<{ [voiceId: string]: string }>({});

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    api
      .searchFishVoices('', 'hi')
      .then((list) => {
        if (cancelled) return;
        const map: { [voiceId: string]: string } = {};
        for (const item of list) {
          map[item.voice_id] = item.title;
        }
        setVoiceTitles((prev) => ({ ...map, ...prev }));
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  useEffect(() => {
    return () => {
      if (refImagePreview) {
        URL.revokeObjectURL(refImagePreview);
      }
    };
  }, [refImagePreview]);

  if (!isOpen) return null;

  const linkedGlobalIds = new Set(
    episodeCharacters.map((c) => c.global_character_id).filter(Boolean) as string[]
  );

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

  const handleCreateGlobal = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setFormError('Character name is required.');
      return;
    }
    if (!gender.trim()) {
      setFormError('Voice gender (e.g. Indian Woman) is required.');
      return;
    }
    if (!refImageFile) {
      setFormError('Character reference image is required so episodes can reuse consistent visuals.');
      return;
    }

    try {
      setIsSubmitting(true);
      setFormError(null);
      const created = await api.createGlobalCharacter({
        name: name.trim(),
        gender: gender.trim(),
        voice_id: voiceId.trim(),
        description: description.trim(),
      });
      await api.uploadGlobalCharacterReference(created.id, refImageFile);

      setName('');
      setGender('');
      setVoiceId('');
      setDescription('');
      handleSelectRefFile(null);
      onRefresh();
    } catch (err: any) {
      setFormError(err?.response?.data?.detail || err?.message || 'Failed to add global character');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleUpdateField = async (
    id: string,
    payload: Partial<Pick<GlobalCharacter, 'name' | 'gender' | 'voice_id' | 'description'>>
  ) => {
    try {
      await api.updateGlobalCharacter(id, payload);
      onRefresh();
    } catch (err) {
      console.error('Failed updating global cast member:', err);
    }
  };

  const handleUploadReference = async (id: string, file: File) => {
    try {
      setUploadingForId(id);
      await api.uploadGlobalCharacterReference(id, file);
      onRefresh();
    } catch (err) {
      console.error('Failed uploading global character portrait:', err);
    } finally {
      setUploadingForId(null);
    }
  };

  const handleDelete = async (gc: GlobalCharacter) => {
    if (
      !window.confirm(
        `Remove "${gc.name}" from the Global Cast library?\n\nExisting episodes that already imported this character will keep their episode copy and portrait.`
      )
    ) {
      return;
    }
    await api.deleteGlobalCharacter(gc.id);
    onRefresh();
  };

  const handleAddToActiveEpisode = async (globalCharId: string) => {
    if (!activeEpisodeId) return;
    try {
      setAddingToEpId(globalCharId);
      await api.addCharactersFromGlobal(activeEpisodeId, [globalCharId]);
      onRefresh();
    } catch (err) {
      console.error('Failed importing global cast character:', err);
    } finally {
      setAddingToEpId(null);
    }
  };

  const handlePickerSelect = async (voice: FishVoiceOption) => {
    setVoiceTitles((prev) => ({ ...prev, [voice.voice_id]: voice.title }));
    if (!pickerTarget) return;
    if (pickerTarget.kind === 'new-global') {
      setVoiceId(voice.voice_id);
    } else if (pickerTarget.kind === 'existing-global') {
      setDraftVoiceIds((prev) => ({ ...prev, [pickerTarget.character.id]: voice.voice_id }));
      await handleUpdateField(pickerTarget.character.id, { voice_id: voice.voice_id });
    }
  };

  const handlePickerClear = async () => {
    if (!pickerTarget) return;
    if (pickerTarget.kind === 'new-global') {
      setVoiceId('');
    } else if (pickerTarget.kind === 'existing-global') {
      setDraftVoiceIds((prev) => ({ ...prev, [pickerTarget.character.id]: '' }));
      await handleUpdateField(pickerTarget.character.id, { voice_id: '' });
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-4xl bg-[#0f1624] border border-slate-700/80 rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[90vh]">
        {/* Header */}
        <div className="px-6 py-4 border-b border-slate-800 flex items-center justify-between gap-3 shrink-0">
          <div className="flex items-center gap-3 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center text-cyan-400 shrink-0">
              <Users className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h3 className="text-base font-bold text-white truncate">
                Global Cast Library ({globalCast.length})
              </h3>
              <p className="text-xs text-slate-400 truncate">
                Define recurring characters once (portrait, visual appearance &amp; Fish Audio voice) and reuse them in any episode.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-400 hover:text-white transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Scrollable Content */}
        <div className="p-6 overflow-y-auto space-y-6 flex-1">
          {/* Create Global Character Card */}
          <form
            onSubmit={handleCreateGlobal}
            className="bg-[#121826] border border-slate-800 rounded-2xl p-4 space-y-3"
          >
            <div className="text-xs font-bold text-cyan-400 uppercase tracking-wider">
              Add Recurring Global Character
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
              <input
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="Character Name * (e.g. Priya)"
                className="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
                required
              />
              <input
                type="text"
                list="global-gender-persona-presets"
                value={gender}
                onChange={(e) => setGender(e.target.value)}
                placeholder="Voice Gender * (e.g. Indian Woman)"
                className="px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
                required
              />
              <datalist id="global-gender-persona-presets">
                {GENDER_PERSONA_PRESETS.map((preset) => (
                  <option key={preset} value={preset} />
                ))}
              </datalist>
              <input
                type="text"
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder="Visual details for photorealism (e.g. 28yo, saree, warm smile)"
                className="md:col-span-2 px-3.5 py-2 rounded-xl bg-slate-900 border border-slate-800 text-sm text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
              />
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0">
                Pinned Fish Voice ID:
              </span>
              <input
                type="text"
                value={voiceId}
                onChange={(e) => setVoiceId(e.target.value)}
                placeholder="Optional Fish Audio Voice ID (leave blank for (gender) fallback)"
                className="flex-1 min-w-[220px] px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 text-xs font-mono text-emerald-300 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
              />
              <button
                type="button"
                onClick={() => setPickerTarget({ kind: 'new-global' })}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-xs font-semibold transition"
              >
                <Sparkles className="w-3.5 h-3.5" />
                <span>Pick Voice</span>
              </button>
              {voiceId.trim() && (
                <>
                  {voiceTitles[voiceId.trim()] && (
                    <span className="text-[11px] px-2 py-0.5 rounded-lg bg-emerald-500/10 text-emerald-300 border border-emerald-500/20">
                      {voiceTitles[voiceId.trim()]}
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => setVoiceId('')}
                    title="Clear pinned voice ID"
                    className="p-1 rounded-lg bg-slate-800 hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 transition"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </>
              )}
            </div>

            {formError && (
              <div className="p-2.5 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-2">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span>{formError}</span>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
              <label className="flex items-center gap-3 px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 hover:border-cyan-500/50 cursor-pointer transition">
                {refImagePreview ? (
                  <img
                    src={refImagePreview}
                    alt="Reference preview"
                    className="w-8 h-8 rounded-lg object-cover border border-cyan-500/40"
                  />
                ) : (
                  <div className="w-8 h-8 rounded-lg bg-slate-800 flex items-center justify-center text-amber-400">
                    <ImageIcon className="w-4 h-4" />
                  </div>
                )}
                <div className="text-left">
                  <div className="text-xs font-semibold text-slate-200 flex items-center gap-1.5">
                    <span>{refImageFile ? refImageFile.name : 'Upload Character Reference Image'}</span>
                    <span
                      className={`text-[10px] px-1.5 py-0.2 rounded ${
                        refImageFile
                          ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                          : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                      }`}
                    >
                      {refImageFile ? 'Selected' : 'Required *'}
                    </span>
                  </div>
                  <div className="text-[10px] text-slate-500">
                    Reused automatically when imported into any episode
                  </div>
                </div>
                <Upload className="w-3.5 h-3.5 text-cyan-400 ml-1" />
                <input
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => handleSelectRefFile(e.target.files?.[0] || null)}
                />
              </label>

              <button
                type="submit"
                disabled={isSubmitting || !name.trim() || !gender.trim() || !refImageFile}
                className="flex items-center gap-1.5 px-4 py-2 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-white font-semibold text-xs transition shadow-lg shadow-cyan-500/20 disabled:opacity-50"
              >
                <Plus className="w-4 h-4" />
                <span>{isSubmitting ? 'Saving...' : 'Save to Global Cast'}</span>
              </button>
            </div>
          </form>

          {/* Saved Global Cast Roster */}
          {globalCast.length === 0 ? (
            <div className="text-center py-10 px-4 border border-dashed border-slate-800 rounded-2xl text-slate-500 text-xs">
              No global cast characters yet. Add recurring characters above or use <strong className="text-slate-300">Save to Global</strong> inside any episode&apos;s cast setup.
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {globalCast.map((gc) => {
                const activeName = draftNames[gc.id] !== undefined ? draftNames[gc.id] : gc.name;
                const activeDesc =
                  draftDescriptions[gc.id] !== undefined ? draftDescriptions[gc.id] : gc.description || '';
                const activeGender =
                  draftGenders[gc.id] !== undefined ? draftGenders[gc.id] : gc.gender || '';
                const activeVoiceId =
                  draftVoiceIds[gc.id] !== undefined ? draftVoiceIds[gc.id] : gc.voice_id || '';
                const trimmedVoiceId = activeVoiceId.trim();
                const voiceTitle = trimmedVoiceId ? voiceTitles[trimmedVoiceId] : undefined;
                const alreadyInActiveEpisode = Boolean(activeEpisodeId && linkedGlobalIds.has(gc.id));

                return (
                  <div
                    key={gc.id}
                    className="bg-[#121826] border border-slate-800 rounded-2xl p-4 flex flex-col justify-between space-y-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0 flex-1 space-y-2">
                        <div className="flex items-center gap-2">
                          <input
                            type="text"
                            value={activeName}
                            onChange={(e) => setDraftNames((prev) => ({ ...prev, [gc.id]: e.target.value }))}
                            onBlur={(e) => {
                              const cleaned = e.target.value.trim();
                              if (cleaned && cleaned !== gc.name) {
                                handleUpdateField(gc.id, { name: cleaned });
                              } else if (!cleaned) {
                                setDraftNames((prev) => ({ ...prev, [gc.id]: gc.name }));
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') e.currentTarget.blur();
                            }}
                            className="font-bold text-white text-sm bg-transparent border-b border-transparent focus:border-cyan-500 focus:outline-none px-0.5 flex-1 min-w-0"
                          />
                          <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20 shrink-0">
                            {gc.default_tag}
                          </span>
                        </div>

                        <input
                          type="text"
                          value={activeDesc}
                          onChange={(e) =>
                            setDraftDescriptions((prev) => ({ ...prev, [gc.id]: e.target.value }))
                          }
                          onBlur={(e) => {
                            if (e.target.value !== (gc.description || '')) {
                              handleUpdateField(gc.id, { description: e.target.value });
                            }
                          }}
                          onKeyDown={(e) => {
                            if (e.key === 'Enter') e.currentTarget.blur();
                          }}
                          placeholder="Visual appearance / outfit description..."
                          className="w-full px-2 py-1 rounded-lg bg-slate-900 border border-slate-800 text-xs text-slate-300 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500"
                        />

                        <div className="flex items-center gap-2">
                          <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0 w-20">
                            Voice Gender:
                          </span>
                          <input
                            type="text"
                            list="global-gender-persona-presets"
                            value={activeGender}
                            onChange={(e) =>
                              setDraftGenders((prev) => ({ ...prev, [gc.id]: e.target.value }))
                            }
                            onBlur={(e) => {
                              const cleaned = e.target.value.trim();
                              if (cleaned !== (gc.gender || '').trim()) {
                                handleUpdateField(gc.id, { gender: cleaned });
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') e.currentTarget.blur();
                            }}
                            placeholder="e.g. Indian Woman"
                            className="px-2 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-[11px] text-cyan-300 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500 flex-1 min-w-0"
                          />
                        </div>

                        <div className="flex items-center gap-1.5">
                          <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0 w-20">
                            Fish Voice ID:
                          </span>
                          <input
                            type="text"
                            value={activeVoiceId}
                            onChange={(e) =>
                              setDraftVoiceIds((prev) => ({ ...prev, [gc.id]: e.target.value }))
                            }
                            onBlur={(e) => {
                              const cleaned = e.target.value.trim();
                              if (cleaned !== (gc.voice_id || '').trim()) {
                                handleUpdateField(gc.id, { voice_id: cleaned });
                              }
                            }}
                            onKeyDown={(e) => {
                              if (e.key === 'Enter') e.currentTarget.blur();
                            }}
                            placeholder="Optional Voice ID (unpinned)"
                            className="px-2 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-[11px] font-mono text-emerald-300 placeholder:text-slate-600 focus:outline-none focus:border-emerald-500 flex-1 min-w-0"
                          />
                          <button
                            type="button"
                            onClick={() => setPickerTarget({ kind: 'existing-global', character: gc })}
                            className="px-2 py-0.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-[10px] font-semibold transition shrink-0"
                          >
                            Pick
                          </button>
                          {trimmedVoiceId && (
                            <button
                              type="button"
                              onClick={() => {
                                setDraftVoiceIds((prev) => ({ ...prev, [gc.id]: '' }));
                                handleUpdateField(gc.id, { voice_id: '' });
                              }}
                              title="Clear pinned voice ID"
                              className="p-0.5 rounded-md bg-slate-800 hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 transition shrink-0"
                            >
                              <X className="w-3 h-3" />
                            </button>
                          )}
                        </div>

                        <div className="text-[10px] font-mono text-slate-500">
                          {trimmedVoiceId ? (
                            <span className="text-emerald-400">
                              Pinned Voice: {voiceTitle || trimmedVoiceId}
                            </span>
                          ) : (
                            <span>
                              Fallback voice: ({(activeGender.trim() || gc.name).toLowerCase()})
                            </span>
                          )}
                        </div>
                      </div>

                      <button
                        onClick={() => handleDelete(gc)}
                        title="Remove from Global Cast"
                        className="p-1.5 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition shrink-0"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>

                    {/* Portrait & Active Episode Import Row */}
                    <div className="pt-2 border-t border-slate-800/80 flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2.5 min-w-0">
                        {gc.reference_image_url ? (
                          <img
                            src={api.getMediaUrl(gc.reference_image_url)}
                            alt={gc.name}
                            className="w-10 h-10 rounded-lg object-cover border border-slate-700 shrink-0"
                          />
                        ) : (
                          <div className="w-10 h-10 rounded-lg bg-slate-800 flex items-center justify-center text-amber-400 shrink-0">
                            <ImageIcon className="w-4 h-4" />
                          </div>
                        )}
                        <label className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 text-[11px] font-medium cursor-pointer transition flex items-center gap-1.5 shrink-0">
                          <Upload className="w-3.5 h-3.5" />
                          <span>
                            {uploadingForId === gc.id
                              ? 'Uploading...'
                              : gc.reference_image_url
                              ? 'Replace Photo'
                              : 'Upload Photo'}
                          </span>
                          <input
                            type="file"
                            accept="image/*"
                            className="hidden"
                            onChange={(e) => {
                              if (e.target.files?.[0]) handleUploadReference(gc.id, e.target.files[0]);
                            }}
                          />
                        </label>
                      </div>

                      {activeEpisodeId && (
                        alreadyInActiveEpisode ? (
                          <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-emerald-300 text-[11px] font-semibold shrink-0">
                            <Check className="w-3.5 h-3.5" />
                            <span>In Episode</span>
                          </span>
                        ) : (
                          <button
                            type="button"
                            onClick={() => handleAddToActiveEpisode(gc.id)}
                            disabled={addingToEpId === gc.id}
                            title={`Add ${gc.name} to ${activeEpisodeTitle || 'current episode'}`}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 text-[11px] font-semibold transition shrink-0 disabled:opacity-50"
                          >
                            <Plus className="w-3.5 h-3.5" />
                            <span>{addingToEpId === gc.id ? 'Adding...' : 'Add to Episode'}</span>
                          </button>
                        )
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>

        <FishVoicePickerModal
          isOpen={pickerTarget !== null}
          targetLabel={
            pickerTarget?.kind === 'new-global'
              ? name.trim() || 'New Global Character'
              : pickerTarget?.kind === 'existing-global'
              ? pickerTarget.character.name
              : ''
          }
          currentVoiceId={
            pickerTarget?.kind === 'new-global'
              ? voiceId
              : pickerTarget?.kind === 'existing-global'
              ? (draftVoiceIds[pickerTarget.character.id] ?? pickerTarget.character.voice_id ?? '')
              : ''
          }
          onSelect={handlePickerSelect}
          onClear={handlePickerClear}
          onClose={() => setPickerTarget(null)}
        />
      </div>
    </div>
  );
};
