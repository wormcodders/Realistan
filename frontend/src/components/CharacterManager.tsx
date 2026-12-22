import React, { useState, useEffect } from 'react';
import {
  Plus,
  Trash2,
  Upload,
  Image,
  AlertCircle,
  Mic,
  X,
  Sparkles,
  Users,
  Check,
  RefreshCw,
  BookmarkPlus,
} from 'lucide-react';
import { Character, FishVoiceOption, GlobalCharacter } from '../types';
import { api } from '../api/client';
import { GENDER_PERSONA_PRESETS } from '../constants/voicePresets';
import { FishVoicePickerModal } from './FishVoicePickerModal';

interface CharacterManagerProps {
  episodeId: string;
  characters: Character[];
  globalCast?: GlobalCharacter[];
  onOpenGlobalCast?: () => void;
  narratorVoice?: string;
  narratorVoiceId?: string;
  onRefresh: () => void;
}

type PickerTarget =
  | { kind: 'narrator' }
  | { kind: 'new-character' }
  | { kind: 'character'; character: Character }
  | null;

export const CharacterManager: React.FC<CharacterManagerProps> = ({
  episodeId,
  characters,
  globalCast = [],
  onOpenGlobalCast,
  narratorVoice,
  narratorVoiceId,
  onRefresh
}) => {
  const [name, setName] = useState('');
  const [gender, setGender] = useState('');
  const [voiceId, setVoiceId] = useState('');
  const [description, setDescription] = useState('');
  const [narratorVoiceDraft, setNarratorVoiceDraft] = useState(narratorVoice || 'Man Voice');
  const [narratorVoiceIdDraft, setNarratorVoiceIdDraft] = useState(narratorVoiceId || '');
  const [savingNarrator, setSavingNarrator] = useState(false);
  const [refImageFile, setRefImageFile] = useState<File | null>(null);
  const [refImagePreview, setRefImagePreview] = useState<string | null>(null);
  const [formError, setFormError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [uploadingForId, setUploadingForId] = useState<string | null>(null);
  const [editingName, setEditingName] = useState<{ [id: string]: string }>({});
  const [editingDescription, setEditingDescription] = useState<{ [id: string]: string }>({});
  const [editingGender, setEditingGender] = useState<{ [id: string]: string }>({});
  const [editingVoiceId, setEditingVoiceId] = useState<{ [id: string]: string }>({});
  const [selectedGlobalIds, setSelectedGlobalIds] = useState<string[]>([]);
  const [importingGlobalIds, setImportingGlobalIds] = useState<string[]>([]);
  const [charActionLoading, setCharActionLoading] = useState<string | null>(null);
  const [pickerTarget, setPickerTarget] = useState<PickerTarget>(null);
  const [voiceTitles, setVoiceTitles] = useState<{ [voiceId: string]: string }>({});

  useEffect(() => {
    setNarratorVoiceDraft(narratorVoice || 'Man Voice');
  }, [narratorVoice]);

  useEffect(() => {
    setNarratorVoiceIdDraft(narratorVoiceId || '');
  }, [narratorVoiceId]);

  useEffect(() => {
    let cancelled = false;
    api.searchFishVoices('', 'hi')
      .then(list => {
        if (cancelled) return;
        const map: { [voiceId: string]: string } = {};
        for (const item of list) {
          map[item.voice_id] = item.title;
        }
        setVoiceTitles(prev => ({ ...map, ...prev }));
      })
      .catch(() => {
        // Non-fatal: voice IDs still display verbatim without friendly catalog labels
      });
    return () => {
      cancelled = true;
    };
  }, []);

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

  const handleSaveNarratorVoiceId = async (val: string) => {
    const cleaned = val.trim();
    setNarratorVoiceIdDraft(cleaned);
    if (cleaned === (narratorVoiceId || '').trim()) return;
    try {
      setSavingNarrator(true);
      await api.updateEpisode(episodeId, { narrator_voice_id: cleaned });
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
        voice_id: voiceId.trim() || '',
        description: description.trim()
      });
      await api.uploadCharacterReference(created.id, refImageFile);

      setName('');
      setGender('');
      setVoiceId('');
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

  const handleUpdateName = async (charId: string, newName: string) => {
    const cleaned = newName.trim();
    if (!cleaned) return;
    try {
      await api.updateCharacter(charId, { name: cleaned });
      onRefresh();
    } catch (err) {
      console.error(err);
    }
  };

  const handleUpdateDescription = async (charId: string, newDescription: string) => {
    try {
      await api.updateCharacter(charId, { description: newDescription });
      onRefresh();
    } catch (err) {
      console.error(err);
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

  const handleUpdateVoiceId = async (charId: string, newVoiceId: string) => {
    const cleaned = newVoiceId.trim();
    setEditingVoiceId(prev => ({ ...prev, [charId]: cleaned }));
    try {
      await api.updateCharacter(charId, { voice_id: cleaned });
      onRefresh();
    } catch (err) {
      console.error(err);
    }
  };

  const handleToggleSelectGlobal = (globalId: string) => {
    setSelectedGlobalIds(prev =>
      prev.includes(globalId) ? prev.filter(id => id !== globalId) : [...prev, globalId]
    );
  };

  const handleImportGlobalIds = async (globalIds: string[]) => {
    if (globalIds.length === 0) return;
    try {
      setImportingGlobalIds(globalIds);
      await api.addCharactersFromGlobal(episodeId, globalIds);
      setSelectedGlobalIds(prev => prev.filter(id => !globalIds.includes(id)));
      onRefresh();
    } catch (err: any) {
      console.error(err);
      setFormError(err?.response?.data?.detail || err?.message || 'Failed to add character from Global Cast');
    } finally {
      setImportingGlobalIds([]);
    }
  };

  const handleSaveToGlobal = async (charId: string) => {
    try {
      setCharActionLoading(`save:${charId}`);
      await api.saveCharacterToGlobal(charId);
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setCharActionLoading(null);
    }
  };

  const handleSyncFromGlobal = async (charId: string) => {
    try {
      setCharActionLoading(`sync:${charId}`);
      await api.syncCharacterFromGlobal(charId);
      setEditingName(prev => {
        const next = { ...prev };
        delete next[charId];
        return next;
      });
      setEditingDescription(prev => {
        const next = { ...prev };
        delete next[charId];
        return next;
      });
      setEditingGender(prev => {
        const next = { ...prev };
        delete next[charId];
        return next;
      });
      setEditingVoiceId(prev => {
        const next = { ...prev };
        delete next[charId];
        return next;
      });
      onRefresh();
    } catch (err) {
      console.error(err);
    } finally {
      setCharActionLoading(null);
    }
  };

  const linkedGlobalIds = new Set(
    characters.map(c => c.global_character_id).filter(Boolean) as string[]
  );
  const globalById = new Map(globalCast.map(gc => [gc.id, gc]));

  const handlePickerSelect = async (voice: FishVoiceOption) => {
    setVoiceTitles(prev => ({ ...prev, [voice.voice_id]: voice.title }));
    if (!pickerTarget) return;
    if (pickerTarget.kind === 'narrator') {
      await handleSaveNarratorVoiceId(voice.voice_id);
    } else if (pickerTarget.kind === 'new-character') {
      setVoiceId(voice.voice_id);
    } else if (pickerTarget.kind === 'character') {
      await handleUpdateVoiceId(pickerTarget.character.id, voice.voice_id);
    }
  };

  const handlePickerClear = async () => {
    if (!pickerTarget) return;
    if (pickerTarget.kind === 'narrator') {
      await handleSaveNarratorVoiceId('');
    } else if (pickerTarget.kind === 'new-character') {
      setVoiceId('');
    } else if (pickerTarget.kind === 'character') {
      await handleUpdateVoiceId(pickerTarget.character.id, '');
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
            Define each character's name, reference portrait (required), voice persona (fallback: <code className="text-cyan-400">(young indian boy) : dialogue</code>), and optional pinned <code className="text-emerald-400">Fish Audio Voice ID</code> for consistent vocal identity across scenes.
          </p>
        </div>
      </div>

      {/* Opening Scene Narrator Voice Setup (Separate from Character Cast Voices) */}
      <div className="bg-[#121826] border border-amber-500/25 rounded-2xl p-4 space-y-3">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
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
              {narratorVoiceIdDraft.trim() ? (
                <span>
                  Pinned Fish Audio Voice:{' '}
                  <code className="text-emerald-300">
                    {voiceTitles[narratorVoiceIdDraft.trim()] || narratorVoiceIdDraft.trim()}
                  </code>
                </span>
              ) : (
                <span>
                  Unpinned · fallback speaks opening narration as{' '}
                  <code className="text-slate-300">
                    ({(narratorVoiceDraft || 'Man Voice').toLowerCase()}) : [storytelling] *narration*
                  </code>
                </span>
              )}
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
              className="px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-700 text-xs font-semibold text-amber-300 placeholder:text-slate-500 focus:outline-none focus:border-amber-400 w-44"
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

        <div className="flex flex-wrap items-center gap-2 pt-2 border-t border-slate-800/70">
          <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0">
            Pinned Fish Voice ID:
          </span>
          <input
            type="text"
            value={narratorVoiceIdDraft}
            onChange={e => setNarratorVoiceIdDraft(e.target.value)}
            onBlur={e => handleSaveNarratorVoiceId(e.target.value)}
            onKeyDown={e => {
              if (e.key === 'Enter') {
                e.preventDefault();
                e.currentTarget.blur();
              }
            }}
            placeholder="Optional Fish Audio Voice ID (leave blank for (man voice) fallback)"
            className="flex-1 min-w-[220px] px-2.5 py-1 rounded-lg bg-slate-900 border border-slate-700 text-[11px] font-mono text-emerald-300 placeholder:text-slate-500 focus:outline-none focus:border-emerald-400"
          />
          <button
            type="button"
            onClick={() => setPickerTarget({ kind: 'narrator' })}
            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-[11px] font-semibold transition"
          >
            <Sparkles className="w-3 h-3" />
            <span>Pick Voice</span>
          </button>
          {narratorVoiceIdDraft.trim() && (
            <button
              type="button"
              onClick={() => handleSaveNarratorVoiceId('')}
              title="Clear pinned voice ID"
              className="p-1 rounded-lg bg-slate-800 hover:bg-rose-500/20 text-slate-400 hover:text-rose-300 transition"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          )}
        </div>
      </div>

      {/* Import from Global Cast Library */}
      <div className="bg-[#121826] border border-emerald-500/25 rounded-2xl p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-emerald-400" />
            <span className="text-xs font-bold text-white uppercase tracking-wider">
              Add from Global Cast ({globalCast.length})
            </span>
            <span className="text-[11px] text-slate-400 hidden sm:inline">
              Reuses saved portrait, appearance, &amp; voice as an independent episode copy
            </span>
          </div>
          <div className="flex items-center gap-2">
            {selectedGlobalIds.length > 0 && (
              <button
                type="button"
                onClick={() => handleImportGlobalIds(selectedGlobalIds)}
                disabled={importingGlobalIds.length > 0}
                className="inline-flex items-center gap-1.5 px-3 py-1 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-slate-950 font-bold text-xs transition disabled:opacity-50"
              >
                <Plus className="w-3.5 h-3.5" />
                <span>Add Selected ({selectedGlobalIds.length})</span>
              </button>
            )}
            {onOpenGlobalCast && (
              <button
                type="button"
                onClick={onOpenGlobalCast}
                className="px-3 py-1 rounded-xl bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition"
              >
                Manage Global Cast
              </button>
            )}
          </div>
        </div>

        {globalCast.length === 0 ? (
          <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-2.5 rounded-xl bg-slate-900/60 border border-slate-800 text-xs text-slate-400">
            <span>
              No global cast characters yet. Add characters once in <strong className="text-slate-200">Global Cast</strong> or click <strong className="text-slate-200">Save to Global</strong> on any episode character card below.
            </span>
            {onOpenGlobalCast && (
              <button
                type="button"
                onClick={onOpenGlobalCast}
                className="px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 text-[11px] font-semibold transition shrink-0"
              >
                + Create Global Cast
              </button>
            )}
          </div>
        ) : (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5">
            {globalCast.map(gc => {
              const inEpisode = linkedGlobalIds.has(gc.id);
              const isSelected = selectedGlobalIds.includes(gc.id);
              const isAdding = importingGlobalIds.includes(gc.id);
              const voiceLabel = gc.voice_id?.trim()
                ? (voiceTitles[gc.voice_id.trim()] || `Voice ${gc.voice_id.trim().slice(0, 8)}`)
                : (gc.gender || 'Default voice');

              return (
                <div
                  key={gc.id}
                  onClick={() => {
                    if (!inEpisode) handleToggleSelectGlobal(gc.id);
                  }}
                  className={`rounded-xl p-2.5 border flex items-center justify-between gap-2 transition ${
                    inEpisode
                      ? 'bg-emerald-950/20 border-emerald-500/25 cursor-default'
                      : isSelected
                      ? 'bg-cyan-950/30 border-cyan-500/50 cursor-pointer'
                      : 'bg-slate-900/70 border-slate-800 hover:border-slate-700 cursor-pointer'
                  }`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    {!inEpisode && (
                      <input
                        type="checkbox"
                        checked={isSelected}
                        onChange={() => {}}
                        className="rounded border-slate-600 bg-slate-950 text-cyan-500 shrink-0"
                      />
                    )}
                    {gc.reference_image_url ? (
                      <img
                        src={api.getMediaUrl(gc.reference_image_url)}
                        alt={gc.name}
                        className="w-9 h-9 rounded-lg object-cover border border-slate-700 shrink-0"
                      />
                    ) : (
                      <div className="w-9 h-9 rounded-lg bg-slate-800 flex items-center justify-center text-amber-400 shrink-0">
                        <Image className="w-4 h-4" />
                      </div>
                    )}
                    <div className="min-w-0">
                      <div className="text-xs font-bold text-white truncate">{gc.name}</div>
                      <div className="text-[10px] text-slate-400 truncate">
                        {gc.default_tag} · {voiceLabel}
                      </div>
                    </div>
                  </div>

                  {inEpisode ? (
                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-lg bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-[10px] font-semibold shrink-0">
                      <Check className="w-3 h-3" />
                      <span>Added</span>
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={e => {
                        e.stopPropagation();
                        handleImportGlobalIds([gc.id]);
                      }}
                      disabled={isAdding || importingGlobalIds.length > 0}
                      className="px-2.5 py-1 rounded-lg bg-cyan-500/15 hover:bg-cyan-500/25 border border-cyan-500/30 text-cyan-300 text-[10px] font-bold transition shrink-0 disabled:opacity-50"
                    >
                      {isAdding ? '...' : '+ Add'}
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Add character card (Manual Per-Episode) */}
      <form
        onSubmit={handleAddCharacter}
        className="bg-[#121826] border border-slate-800 rounded-2xl p-4 space-y-3"
      >
        <div className="text-xs font-bold text-cyan-400 uppercase tracking-wider">
          Or Add Character Manually (This Episode Only)
        </div>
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
            {GENDER_PERSONA_PRESETS.map(preset => (
              <option key={preset} value={preset} />
            ))}
          </datalist>
          <input
            type="text"
            value={description}
            onChange={e => setDescription(e.target.value)}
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
            onChange={e => setVoiceId(e.target.value)}
            placeholder="Optional Fish Audio Voice ID (leave blank to use (gender) fallback)"
            className="flex-1 min-w-[220px] px-3 py-1.5 rounded-xl bg-slate-900 border border-slate-800 text-xs font-mono text-emerald-300 placeholder:text-slate-500 focus:outline-none focus:border-emerald-500"
          />
          <button
            type="button"
            onClick={() => setPickerTarget({ kind: 'new-character' })}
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
          const activeName = editingName[char.id] !== undefined ? editingName[char.id] : char.name;
          const activeDesc =
            editingDescription[char.id] !== undefined ? editingDescription[char.id] : (char.description || '');
          const activeGender = editingGender[char.id] !== undefined ? editingGender[char.id] : (char.gender || '');
          const activeVoiceId = editingVoiceId[char.id] !== undefined ? editingVoiceId[char.id] : (char.voice_id || '');
          const trimmedVoiceId = activeVoiceId.trim();
          const voiceTitle = trimmedVoiceId ? voiceTitles[trimmedVoiceId] : undefined;
          const linkedGlobal = char.global_character_id ? globalById.get(char.global_character_id) : undefined;
          const isSavingGlobal = charActionLoading === `save:${char.id}`;
          const isSyncingGlobal = charActionLoading === `sync:${char.id}`;

          return (
            <div
              key={char.id}
              className="bg-[#121826] border border-slate-800 rounded-2xl p-4 flex flex-col justify-between space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0 flex-1">
                  <div className="flex items-center flex-wrap gap-2">
                    <input
                      type="text"
                      value={activeName}
                      onChange={e => setEditingName(prev => ({ ...prev, [char.id]: e.target.value }))}
                      onBlur={e => {
                        const val = e.target.value.trim();
                        if (val && val !== char.name) {
                          handleUpdateName(char.id, val);
                        } else if (!val) {
                          setEditingName(prev => ({ ...prev, [char.id]: char.name }));
                        }
                      }}
                      onKeyDown={e => {
                        if (e.key === 'Enter') e.currentTarget.blur();
                      }}
                      className="font-bold text-white text-sm bg-transparent border-b border-transparent focus:border-cyan-500 focus:outline-none px-0.5 min-w-[80px] max-w-[160px]"
                    />
                    <span className="text-[11px] font-mono px-2 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">
                      {char.tag}
                    </span>
                    <span className="text-[10px] font-bold px-1.5 py-0.5 rounded bg-slate-800 text-slate-400 uppercase">
                      Slot S{char.speaker_slot}
                    </span>
                    {linkedGlobal ? (
                      <span className="text-[10px] font-semibold px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-300 border border-emerald-500/25">
                        Global Cast
                      </span>
                    ) : (
                      <span className="text-[10px] font-medium px-1.5 py-0.5 rounded bg-slate-800/80 text-slate-400 border border-slate-700/70">
                        Episode Only
                      </span>
                    )}
                  </div>
                  <input
                    type="text"
                    value={activeDesc}
                    onChange={e => setEditingDescription(prev => ({ ...prev, [char.id]: e.target.value }))}
                    onBlur={e => {
                      if (e.target.value !== (char.description || '')) {
                        handleUpdateDescription(char.id, e.target.value);
                      }
                    }}
                    onKeyDown={e => {
                      if (e.key === 'Enter') e.currentTarget.blur();
                    }}
                    placeholder="No visual description yet (click to edit)"
                    className="w-full mt-1.5 px-2 py-0.5 rounded-lg bg-slate-900/70 border border-slate-800/80 text-xs text-slate-300 placeholder:text-slate-600 focus:outline-none focus:border-cyan-500"
                  />
                  <div className="mt-2.5 space-y-1.5">
                    <div className="flex items-center gap-2">
                      <span className="text-[10px] font-semibold text-slate-400 uppercase tracking-wider shrink-0 w-20">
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
                        onChange={e => setEditingVoiceId(prev => ({ ...prev, [char.id]: e.target.value }))}
                        onBlur={e => {
                          const val = e.target.value.trim();
                          if (val !== (char.voice_id || '').trim()) {
                            handleUpdateVoiceId(char.id, val);
                          }
                        }}
                        onKeyDown={e => {
                          if (e.key === 'Enter') {
                            e.currentTarget.blur();
                          }
                        }}
                        placeholder="Optional Voice ID (unpinned)"
                        className="px-2 py-0.5 rounded-lg bg-slate-900 border border-slate-800 text-[11px] font-mono text-emerald-300 placeholder:text-slate-600 focus:outline-none focus:border-emerald-500 flex-1 min-w-0"
                      />
                      <button
                        type="button"
                        onClick={() => setPickerTarget({ kind: 'character', character: char })}
                        className="px-2 py-0.5 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 text-[10px] font-semibold transition shrink-0"
                      >
                        Pick
                      </button>
                      {trimmedVoiceId && (
                        <button
                          type="button"
                          onClick={() => handleUpdateVoiceId(char.id, '')}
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
                          Pinned Voice: {voiceTitle || trimmedVoiceId} (sends dialogue without speaker prefix)
                        </span>
                      ) : (
                        <span>
                          Unpinned · fallback: <span className="text-slate-300">({(activeGender.trim() || char.name).toLowerCase()}) : *dialogue*</span>
                        </span>
                      )}
                    </div>
                  </div>
                </div>

                <button
                  onClick={() => handleDelete(char.id)}
                  title="Remove from this episode"
                  className="p-1.5 text-slate-500 hover:text-rose-400 hover:bg-rose-500/10 rounded-lg transition"
                >
                  <Trash2 className="w-4 h-4" />
                </button>
              </div>

              {/* Global Sync / Save Row */}
              <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-slate-800/70">
                {linkedGlobal ? (
                  <button
                    type="button"
                    onClick={() => handleSyncFromGlobal(char.id)}
                    disabled={isSyncingGlobal}
                    title={`Pull latest portrait, identity, and voice for ${linkedGlobal.name} from Global Cast`}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-emerald-500/10 hover:bg-emerald-500/20 border border-emerald-500/30 text-emerald-300 text-[11px] font-medium transition disabled:opacity-50"
                  >
                    <RefreshCw className={`w-3 h-3 ${isSyncingGlobal ? 'animate-spin' : ''}`} />
                    <span>{isSyncingGlobal ? 'Syncing...' : 'Sync from Global'}</span>
                  </button>
                ) : (
                  <button
                    type="button"
                    onClick={() => handleSaveToGlobal(char.id)}
                    disabled={isSavingGlobal || !char.reference_image_url}
                    title={
                      !char.reference_image_url
                        ? 'Upload a reference portrait before saving to Global Cast'
                        : 'Save this character to Global Cast for reuse in other episodes'
                    }
                    className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-lg bg-cyan-500/10 hover:bg-cyan-500/20 border border-cyan-500/30 text-cyan-300 text-[11px] font-medium transition disabled:opacity-40"
                  >
                    <BookmarkPlus className="w-3.5 h-3.5" />
                    <span>{isSavingGlobal ? 'Saving...' : 'Save to Global'}</span>
                  </button>
                )}

                {linkedGlobal && (
                  <button
                    type="button"
                    onClick={() => handleSaveToGlobal(char.id)}
                    disabled={isSavingGlobal}
                    title="Update the Global Cast entry with your edits from this episode"
                    className="text-[10px] text-slate-400 hover:text-cyan-300 transition disabled:opacity-50"
                  >
                    {isSavingGlobal ? 'Pushing...' : 'Update Global Profile'}
                  </button>
                )}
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

      <FishVoicePickerModal
        isOpen={pickerTarget !== null}
        targetLabel={
          pickerTarget?.kind === 'narrator'
            ? 'Opening Narrator'
            : pickerTarget?.kind === 'new-character'
            ? name.trim() || 'New Character'
            : pickerTarget?.kind === 'character'
            ? pickerTarget.character.name
            : ''
        }
        currentVoiceId={
          pickerTarget?.kind === 'narrator'
            ? narratorVoiceIdDraft
            : pickerTarget?.kind === 'new-character'
            ? voiceId
            : pickerTarget?.kind === 'character'
            ? (editingVoiceId[pickerTarget.character.id] ?? pickerTarget.character.voice_id ?? '')
            : ''
        }
        onSelect={handlePickerSelect}
        onClear={handlePickerClear}
        onClose={() => setPickerTarget(null)}
      />
    </div>
  );
};
