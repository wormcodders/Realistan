import React, { useState, useRef } from 'react';
import { Character } from '../types';

interface MentionInputProps {
  value: string;
  onChange: (val: string) => void;
  characters: Character[];
  placeholder?: string;
  className?: string;
  rows?: number;
}

export const MentionInput: React.FC<MentionInputProps> = ({
  value,
  onChange,
  characters,
  placeholder = "Write prompt... type @ to mention a character",
  className = "",
  rows = 3
}) => {
  const [showDropdown, setShowDropdown] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const textareaRef = useRef<HTMLTextAreaElement>(null);

  const handleInputChange = (e: React.ChangeEvent<HTMLTextAreaElement>) => {
    const val = e.target.value;
    onChange(val);

    const cursorPos = e.target.selectionStart;
    const textBeforeCursor = val.slice(0, cursorPos);
    const lastAtIdx = textBeforeCursor.lastIndexOf("@");

    if (lastAtIdx !== -1 && lastAtIdx === cursorPos - 1) {
      setShowDropdown(true);
      setSearchQuery("");
    } else if (lastAtIdx !== -1 && cursorPos > lastAtIdx) {
      const query = textBeforeCursor.slice(lastAtIdx + 1);
      if (!query.includes(" ")) {
        setShowDropdown(true);
        setSearchQuery(query.toLowerCase());
      } else {
        setShowDropdown(false);
      }
    } else {
      setShowDropdown(false);
    }
  };

  const handleSelectCharacter = (char: Character) => {
    if (!textareaRef.current) return;
    const cursorPos = textareaRef.current.selectionStart;
    const textBeforeCursor = value.slice(0, cursorPos);
    const textAfterCursor = value.slice(cursorPos);
    const lastAtIdx = textBeforeCursor.lastIndexOf("@");

    const newText = textBeforeCursor.slice(0, lastAtIdx) + char.tag + " " + textAfterCursor;
    onChange(newText);
    setShowDropdown(false);

    setTimeout(() => {
      if (textareaRef.current) {
        const nextPos = lastAtIdx + char.tag.length + 1;
        textareaRef.current.focus();
        textareaRef.current.setSelectionRange(nextPos, nextPos);
      }
    }, 10);
  };

  const filtered = characters.filter(
    c => c.name.toLowerCase().includes(searchQuery) || c.tag.toLowerCase().includes(searchQuery)
  );

  return (
    <div className="relative w-full">
      <textarea
        ref={textareaRef}
        value={value}
        onChange={handleInputChange}
        placeholder={placeholder}
        rows={rows}
        className={`w-full rounded-xl bg-slate-900/60 border border-slate-800 p-3 text-sm text-slate-100 placeholder:text-slate-500 focus:outline-none focus:ring-1 focus:ring-cyan-500 focus:border-cyan-500 transition resize-none ${className}`}
      />

      {showDropdown && filtered.length > 0 && (
        <div className="absolute left-2 bottom-full mb-1 z-30 w-64 max-h-48 overflow-y-auto bg-[#161F30] border border-slate-700/80 rounded-xl shadow-2xl p-1.5 space-y-1">
          <div className="text-[10px] font-bold text-slate-400 px-2 py-1 uppercase tracking-wider">
            Mention Project Character
          </div>
          {filtered.map(c => (
            <button
              key={c.id}
              type="button"
              onClick={() => handleSelectCharacter(c)}
              className="w-full text-left px-2.5 py-1.5 rounded-lg hover:bg-slate-800/80 transition flex items-center justify-between group"
            >
              <div>
                <div className="text-xs font-semibold text-white group-hover:text-cyan-400">
                  {c.name}
                </div>
                <div className="text-[10px] text-slate-400 truncate max-w-[150px]">
                  {c.description || "No visual description"}
                </div>
              </div>
              <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-cyan-500/10 text-cyan-400 border border-cyan-500/20">
                {c.tag}
              </span>
            </button>
          ))}
        </div>
      )}
    </div>
  );
};
