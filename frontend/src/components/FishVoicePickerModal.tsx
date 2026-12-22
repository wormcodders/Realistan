import React, { useEffect, useState } from 'react';
import { Check, Loader2, Mic, Search, Sparkles, VolumeX, X } from 'lucide-react';
import { FishVoiceOption } from '../types';
import { api } from '../api/client';

interface FishVoicePickerModalProps {
  isOpen: boolean;
  targetLabel: string;
  currentVoiceId?: string;
  onSelect: (voice: FishVoiceOption) => void;
  onClear?: () => void;
  onClose: () => void;
}

const LANGUAGE_FILTERS: Array<{ value: string; label: string }> = [
  { value: 'hi', label: 'Hindi / Indian' },
  { value: 'en', label: 'English' },
  { value: 'all', label: 'All Languages' },
];

export const FishVoicePickerModal: React.FC<FishVoicePickerModalProps> = ({
  isOpen,
  targetLabel,
  currentVoiceId,
  onSelect,
  onClear,
  onClose,
}) => {
  const [query, setQuery] = useState('');
  const [language, setLanguage] = useState('hi');
  const [customId, setCustomId] = useState('');
  const [voices, setVoices] = useState<FishVoiceOption[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    setCustomId(currentVoiceId || '');
  }, [isOpen, currentVoiceId]);

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setLoading(true);
      setError(null);
      try {
        const list = await api.searchFishVoices(query.trim(), language);
        if (!cancelled) {
          setVoices(list);
        }
      } catch (err: any) {
        if (!cancelled) {
          setError(err.response?.data?.detail || err.message || 'Failed to load Fish Audio voices');
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }, 220);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [isOpen, query, language]);

  if (!isOpen) return null;

  const trimmedCustomId = customId.trim();
  const normalizedCurrent = (currentVoiceId || '').trim();

  const handleApplyCustom = (e: React.FormEvent) => {
    e.preventDefault();
    if (!trimmedCustomId) return;
    onSelect({
      voice_id: trimmedCustomId,
      title: `Custom Voice (${trimmedCustomId.slice(0, 8)}...)`,
      languages: [],
      tags: ['custom'],
      curated: false,
    });
    onClose();
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/75 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-2xl bg-[#0f1624] border border-slate-700/80 rounded-2xl shadow-2xl overflow-hidden flex flex-col max-h-[85vh]">
        {/* Header */}
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5 min-w-0">
            <div className="w-9 h-9 rounded-xl bg-cyan-500/15 border border-cyan-500/30 flex items-center justify-center text-cyan-400 shrink-0">
              <Mic className="w-4 h-4" />
            </div>
            <div className="min-w-0">
              <h3 className="text-sm font-bold text-white truncate">
                Pin Fish Audio Voice — {targetLabel}
              </h3>
              <p className="text-[11px] text-slate-400 truncate">
                Lock a consistent vocal identity across all scenes, or leave unpinned for (gender) fallback.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800 transition"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Search & Language Filter */}
        <div className="p-4 border-b border-slate-800/80 space-y-3 bg-[#121a2a]">
          <div className="flex flex-col sm:flex-row gap-2.5">
            <div className="relative flex-1">
              <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={query}
                onChange={e => setQuery(e.target.value)}
                placeholder="Search Fish Audio voices (e.g. Hindi, narrator, girl, male, calm)..."
                className="w-full pl-9 pr-3 py-2 rounded-xl bg-slate-900 border border-slate-700 text-xs text-white placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
              />
            </div>

            <div className="flex items-center gap-1 bg-slate-900 p-1 rounded-xl border border-slate-800 shrink-0">
              {LANGUAGE_FILTERS.map(opt => (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setLanguage(opt.value)}
                  className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold transition ${
                    language === opt.value
                      ? 'bg-cyan-500/20 text-cyan-300 border border-cyan-500/30'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          </div>

          {/* Direct Paste Custom Voice ID */}
          <form onSubmit={handleApplyCustom} className="flex items-center gap-2">
            <input
              type="text"
              value={customId}
              onChange={e => setCustomId(e.target.value)}
              placeholder="Or paste any Fish Audio Voice ID directly (e.g. 6366ea69a97d41ada9eb855a64e56fba)"
              className="flex-1 px-3 py-1.5 rounded-xl bg-slate-900/90 border border-slate-800 text-[11px] font-mono text-cyan-200 placeholder:text-slate-500 focus:outline-none focus:border-cyan-500"
            />
            <button
              type="submit"
              disabled={!trimmedCustomId}
              className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold text-slate-200 transition disabled:opacity-40 shrink-0"
            >
              Use ID
            </button>
          </form>
        </div>

        {/* Voice List */}
        <div className="flex-1 overflow-y-auto p-4 space-y-2.5">
          {loading && voices.length === 0 && (
            <div className="py-10 flex flex-col items-center justify-center text-slate-400 text-xs gap-2">
              <Loader2 className="w-5 h-5 animate-spin text-cyan-400" />
              <span>Searching Fish Audio voices...</span>
            </div>
          )}

          {error && (
            <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs">
              {error}
            </div>
          )}

          {!loading && voices.length === 0 && !error && (
            <div className="py-10 text-center text-xs text-slate-500">
              No matching voices found. Try clearing the search box or switching to All Languages.
            </div>
          )}

          {voices.map(voice => {
            const isSelected = normalizedCurrent === voice.voice_id;
            return (
              <button
                key={voice.voice_id}
                type="button"
                onClick={() => {
                  onSelect(voice);
                  onClose();
                }}
                className={`w-full text-left p-3 rounded-xl border transition flex items-start justify-between gap-3 ${
                  isSelected
                    ? 'bg-cyan-500/15 border-cyan-400/60'
                    : 'bg-[#131b2c] border-slate-800 hover:border-cyan-500/40 hover:bg-[#172136]'
                }`}
              >
                <div className="space-y-1.5 min-w-0">
                  <div className="flex items-center flex-wrap gap-2">
                    <span className="text-xs font-bold text-white truncate">
                      {voice.title}
                    </span>
                    {voice.curated && (
                      <span className="inline-flex items-center gap-1 text-[10px] px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-300 border border-amber-500/30 font-medium">
                        <Sparkles className="w-2.5 h-2.5" />
                        Recommended
                      </span>
                    )}
                    {voice.languages.map(lang => (
                      <span
                        key={lang}
                        className="text-[10px] px-1.5 py-0.5 rounded bg-slate-800 text-slate-300 uppercase font-mono"
                      >
                        {lang}
                      </span>
                    ))}
                  </div>

                  {voice.tags.length > 0 && (
                    <div className="flex flex-wrap gap-1">
                      {voice.tags.map(tag => (
                        <span
                          key={tag}
                          className="text-[10px] px-1.5 py-0.5 rounded bg-slate-900/90 text-slate-400 border border-slate-800"
                        >
                          {tag}
                        </span>
                      ))}
                    </div>
                  )}

                  <div className="text-[10px] font-mono text-slate-500 truncate">
                    ID: {voice.voice_id}
                  </div>
                </div>

                <div className="shrink-0 flex items-center gap-1.5 pt-0.5">
                  {isSelected ? (
                    <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-cyan-500/20 text-cyan-300 border border-cyan-500/40 text-[11px] font-semibold">
                      <Check className="w-3.5 h-3.5" />
                      Pinned
                    </span>
                  ) : (
                    <span className="px-2.5 py-1 rounded-lg bg-slate-800 text-slate-200 text-[11px] font-semibold">
                      Select
                    </span>
                  )}
                </div>
              </button>
            );
          })}
        </div>

        {/* Footer */}
        <div className="px-5 py-3 border-t border-slate-800 bg-[#0d1320] flex items-center justify-between gap-3">
          {onClear && normalizedCurrent ? (
            <button
              type="button"
              onClick={() => {
                onClear();
                onClose();
              }}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-rose-500/15 hover:text-rose-300 border border-slate-700 hover:border-rose-500/30 text-slate-300 text-xs font-medium transition"
            >
              <VolumeX className="w-3.5 h-3.5" />
              <span>Unpin Voice (Use Gender Fallback)</span>
            </button>
          ) : (
            <span className="text-[11px] text-slate-500">
              {loading ? 'Refreshing catalog...' : `${voices.length} voice${voices.length === 1 ? '' : 's'} shown`}
            </span>
          )}

          <button
            type="button"
            onClick={onClose}
            className="px-3.5 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-semibold transition"
          >
            Close
          </button>
        </div>
      </div>
    </div>
  );
};
