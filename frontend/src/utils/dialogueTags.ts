const TAG_CONNECTOR_WORDS = new Set([
  'and', 'or', 'with', 'in', 'of', 'the', 'a', 'an', 'to', 'for', 'at', 'but',
]);

/**
 * Repairs malformed emotion/expression brackets while ensuring stacked tags stay separated:
 * 1. Heals broken '[surprised, [happy]' -> '[surprised] [happy]'.
 * 2. Heals missing opening '[' outside existing '[...]' spans (e.g. 'confident]' -> '[confident]').
 * 3. Splits comma-separated tags like '[surprised, happy]' -> '[surprised] [happy]'.
 */
export function repairMissingTagBrackets(text: string): string {
  if (!text) return text;

  let healed = text;
  let prev: string | null = null;
  while (prev !== healed) {
    prev = healed;
    healed = healed.replace(/\[([^\[\]]+?)\s*,\s*\[([^\[\]]+?)\]/g, '[$1] [$2]');
  }

  healed = healed.replace(
    /(\[[^\]]*\])|(^|[\s:])([a-zA-Z_]+(?:\s*,\s*[a-zA-Z_]+)*)\]/g,
    (full, balanced, prefix, body) => {
      if (balanced !== undefined) return balanced;
      return `${prefix}[${body}]`;
    },
  );

  healed = healed.replace(/\[([^\[\]]+)\]/g, (full, inner: string) => {
    const trimmed = inner.trim();
    if (!trimmed.includes(',')) return full;
    const parts = trimmed.split(',').map((p) => p.trim());
    if (parts.some((p) => !p)) return full;
    for (const part of parts) {
      const words = part.toLowerCase().match(/[a-z_]+/g) || [];
      if (words.length === 0 || words.length > 3 || words.some((w) => TAG_CONNECTOR_WORDS.has(w))) {
        return full;
      }
    }
    return parts.map((p) => `[${p}]`).join(' ');
  });

  healed = healed.replace(/\]\s*\[/g, '] [');
  return healed;
}
